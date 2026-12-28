"""API del asistente, compatible con OpenAI, para que Open WebUI la use como un modelo más.

Seguridad:
  - Solo acepta llamadas con la clave ASISTENTE_API_KEY (la conoce Open WebUI) y desde la red interna
    de Docker (el puerto no se publica).
  - La identidad del usuario llega en un JWT firmado por Open WebUI (X-OpenWebUI-User-Jwt, HS256 con
    FORWARD_USER_INFO_HEADER_JWT_SECRET). Sin JWT válido no se responde.
  - Los grupos llegan en X-OpenWebUI-User-Groups. Según dominios/<d>/dominio.yml se traducen a áreas (qué tablas
    puede leer el SQL, app.areas) y a grupos de documentos (app.grupos). Nunca los decide el LLM.
  - Cada dominio (empresa) de DOMINIOS es un modelo distinto: asistente-censo, asistente-fruticola…

Flujo: última pregunta (reescrita con el historial si hace falta) → enrutador → SQL o documentos.
Las respuestas SQL con varias filas traen un enlace /descargas/<id> para bajarlas en Excel (asistente/exportar.py).
Uso local:  uv run uvicorn asistente.app:app --port 8000
"""

from __future__ import annotations

import json
import logging
from logging.handlers import TimedRotatingFileHandler
import os
import re
import threading
import time
import uuid

import jwt
import psycopg
from fastapi import Cookie, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from asistente import exportar, sql as sql_path
from dominios.config import Domain, by_model, enabled, load, normalize_group
from rag import buscar
from rag.enrutar import route

log = logging.getLogger("asistente")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Registro de uso (Ley 21.719): quién preguntó, qué camino tomó, qué SQL corrió y cuánto tardó. No guarda la
# pregunta ni la respuesta. Un archivo por día en /registros; se conservan RETENCION_DIAS días.
usage = logging.getLogger("asistente.uso")
usage.propagate = False
if os.path.isdir(os.getenv("REGISTRO_DIR", "/registros")):
    _handler = TimedRotatingFileHandler(os.path.join(os.getenv("REGISTRO_DIR", "/registros"), "uso.jsonl"),
                                        when="midnight", backupCount=int(os.getenv("RETENCION_DIAS", "90")),
                                        encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(message)s"))
    usage.addHandler(_handler)
    usage.setLevel(logging.INFO)

API_KEY = os.environ.get("ASISTENTE_API_KEY", "")
JWT_SECRET = os.environ.get("FORWARD_USER_INFO_HEADER_JWT_SECRET", "")
LOCK = threading.Lock()  # una pregunta a la vez: el LLM y el reranker comparten la máquina

CONDENSE_PROMPT = """Reescribe la ÚLTIMA pregunta del usuario para que se entienda sola, sin la conversación
anterior (completa el territorio, la variable o el periodo que se sobreentienden). Si ya se entiende sola,
devuélvela igual. Responde solo con la pregunta reescrita."""

app = FastAPI(title="Asistente IA local", docs_url=None, redoc_url=None, openapi_url=None)


# ----------------------------------------------------------------------------- identidad
def authenticate(authorization: str | None, user_jwt: str | None, groups_header: str | None) -> dict:
    if not API_KEY or authorization != f"Bearer {API_KEY}":
        raise HTTPException(401, "Clave del asistente inválida")
    if not JWT_SECRET or not user_jwt:
        raise HTTPException(401, "Falta la identidad del usuario")
    try:
        claims = jwt.decode(user_jwt, JWT_SECRET, algorithms=["HS256"], issuer="open-webui",
                            options={"require": ["exp", "sub", "iss"]})
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"Identidad inválida: {type(e).__name__}") from e
    if claims.get("role") not in ("user", "admin"):
        raise HTTPException(403, "Usuario sin acceso")
    groups = sorted({normalize_group(g) for g in (groups_header or "").split(",") if g.strip()})
    return {"id": claims["sub"], "role": claims["role"], "groups": groups}


# ----------------------------------------------------------------------------- respuesta
def standalone_question(messages: list[dict]) -> str:
    user_turns = [m for m in messages if m.get("role") == "user"]
    last = content_text(user_turns[-1]) if user_turns else ""
    if len(user_turns) < 2:
        return last
    history = "\n".join(f"{m['role']}: {content_text(m)[:600]}" for m in messages[-7:-1] if m.get("role") in ("user", "assistant"))
    rewritten = sql_path.chat([{"role": "system", "content": CONDENSE_PROMPT},
                               {"role": "user", "content": f"Conversación:\n{history}\n\nÚltima pregunta: {last}"}],
                              num_predict=120).strip()
    return rewritten.splitlines()[0].strip() if rewritten else last


def content_text(message: dict) -> str:
    c = message.get("content", "")
    if isinstance(c, list):  # formato con partes (texto, imágenes)
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return str(c).strip()


def documents_markdown(a: buscar.Answer) -> str:
    if not a.fragments:
        return a.text
    cited = a.cited or []
    sources = "\n".join(f"{i}. {a.fragments[i - 1].citation}" for i in cited)
    others = [f.citation for i, f in enumerate(a.fragments, 1) if i not in cited]
    out = a.text
    if sources:
        out += f"\n\n**Fuentes**\n\n{sources}"
    if others:
        out += "\n\n<details>\n<summary>Otros fragmentos revisados</summary>\n\n" + "\n".join(f"- {c}" for c in others) + "\n</details>"
    return out


def respond(messages: list[dict], user: dict, domain: Domain) -> tuple[str, dict]:
    t0 = time.perf_counter()
    areas = domain.user_areas(user["groups"]) if domain.restricted else None
    doc_groups = domain.user_doc_groups(user["groups"])
    with LOCK:
        question = standalone_question(messages)
        r = route(question, domain) if domain.has_docs else {"ruta": "sql"}   # empresa sin documentos cargados
        if r["ruta"] == "sql":
            a = sql_path.answer(question, domain, areas)
            text = sql_path.to_markdown(a, domain)
            meta = {"ruta": "sql", "sql": a.sql, "error": a.error, "intentos": a.attempts, "sin_acceso": a.denied}
            if not a.error and len(a.rows) > 1:  # una sola fila (un total) no necesita planilla
                eid = exportar.create(user["id"], domain.key, question, a.sql, areas)
                text += exportar.link_markdown(eid, len(a.rows), a.truncated, sql_path.SHOW_ROWS)
                meta["exportacion"] = eid
        else:
            a = buscar.answer(question, doc_groups, domain.key)
            text = documents_markdown(a)
            meta = {"ruta": "documentos", "fuentes": [f.citation for f in a.fragments], "citadas": a.cited}
    if question != content_text([m for m in messages if m.get("role") == "user"][-1]):
        text = f"_Entendí la pregunta como: «{question}»_\n\n{text}"
    meta.update({"pregunta": question, "total_s": round(time.perf_counter() - t0, 1)})
    # Registro mínimo (Ley 21.719): quién, qué camino y cuánto tardó; no se guarda la respuesta.
    usage.info(json.dumps({"fecha_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "usuario": user["id"],
                           "dominio": domain.key, "areas": areas, "grupos_documentos": doc_groups,
                           "ruta": meta["ruta"], "sql": meta.get("sql"), "exportacion": meta.get("exportacion"),
                           "total_s": meta["total_s"]}, ensure_ascii=False))
    log.info("pregunta respondida por %s en %.1f s", meta["ruta"], meta["total_s"])
    return text, meta


# ----------------------------------------------------------------------------- API OpenAI
@app.get("/v1/models")
def models(authorization: str | None = Header(None)):
    if not API_KEY or authorization != f"Bearer {API_KEY}":
        raise HTTPException(401, "Clave del asistente inválida")
    return {"object": "list", "data": [{"id": d.model_id, "object": "model", "created": 0, "owned_by": "ia-local",
                                        "name": d.model_name} for d in enabled()]}


@app.get("/salud")
def health():
    return {"ok": True}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request,
                           authorization: str | None = Header(None),
                           x_openwebui_user_jwt: str | None = Header(None),
                           x_openwebui_user_groups: str | None = Header(None)):
    user = authenticate(authorization, x_openwebui_user_jwt, x_openwebui_user_groups)
    body = await request.json()
    try:
        domain = by_model(body.get("model"))
    except KeyError:
        raise HTTPException(404, "Modelo desconocido") from None
    messages = body.get("messages", [])
    if not any(m.get("role") == "user" for m in messages):
        raise HTTPException(400, "Sin pregunta")
    from starlette.concurrency import run_in_threadpool

    text, meta = await run_in_threadpool(respond, messages, user, domain)
    cid, created = f"chatcmpl-{uuid.uuid4().hex[:12]}", int(time.time())
    if not body.get("stream"):
        return JSONResponse({"id": cid, "object": "chat.completion", "created": created, "model": domain.model_id,
                             "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                                          "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                             "asistente": meta})

    def stream():
        def chunk(delta: dict, finish=None) -> str:
            return "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": created,
                                          "model": domain.model_id, "choices": [{"index": 0, "delta": delta,
                                                                          "finish_reason": finish}]},
                                         ensure_ascii=False) + "\n\n"
        yield chunk({"role": "assistant"})
        for piece in re.split(r"(?<=\n)", text):
            yield chunk({"content": piece})
        yield chunk({}, "stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


# ----------------------------------------------------------------------------- descargas en Excel
def notice(title: str, body: str, status: int) -> HTMLResponse:
    html = (f"<!DOCTYPE html><html lang='es'><meta charset='utf-8'><title>{title}</title>"
            "<body style='font-family:system-ui,sans-serif;max-width:36rem;margin:4rem auto;line-height:1.5'>"
            f"<h1 style='font-size:1.3rem'>{title}</h1><p>{body}</p><p><a href='/'>Volver al chat</a></p></body></html>")
    return HTMLResponse(html, status, headers={"Cache-Control": "no-store"})


@app.get("/descargas/{eid}")
def download(eid: str, authorization: str | None = Header(None), token: str | None = Cookie(None)):
    """Llega por la puerta web (nginx). Solo descarga quien hizo la pregunta, con su sesión de Open WebUI."""
    spec = exportar.load(eid)
    if spec is None:
        return notice("El enlace ya no sirve", f"Los enlaces de descarga duran {exportar.HOURS:g} horas. "
                      "Vuelve a hacer la pregunta en el chat para obtener uno nuevo.", 404)
    user = exportar.session_user(authorization, token)
    if user is None:
        return notice("Inicia sesión", "Abre el chat, inicia sesión con tu usuario y vuelve a hacer clic en el "
                      "enlace de descarga.", 401)
    if user["id"] != spec["usuario"]:
        usage.info(json.dumps({"fecha_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "usuario": user["id"],
                               "evento": "descarga_rechazada", "exportacion": eid, "dueno": spec["usuario"]},
                              ensure_ascii=False))
        return notice("Este enlace es de otra persona", "Solo puede descargar el archivo quien hizo la pregunta. "
                      "Hazla tú en el chat para obtener tu propio enlace.", 403)
    t0 = time.perf_counter()
    try:
        cols, rows, truncated = exportar.fetch(spec["sql"], spec["areas"])
    except psycopg.Error as e:
        log.warning("descarga %s falló: %s", eid, str(e).strip().splitlines()[0][:200])
        return notice("No se pudo generar el archivo", "La consulta no terminó (puede ser muy grande). Acota la "
                      "pregunta, por ejemplo por fecha, y vuelve a intentarlo.", 500)
    try:
        company = load(spec["dominio"]).name
    except Exception:  # noqa: BLE001
        company = spec["dominio"]
    data = exportar.workbook(cols, rows, truncated, question=spec["pregunta"], sql=spec["sql"], company=company)
    # Registro (Ley 21.719): quién bajó qué consulta y cuántas filas; no los datos.
    usage.info(json.dumps({"fecha_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "usuario": user["id"],
                           "evento": "descarga", "exportacion": eid, "dominio": spec["dominio"],
                           "areas": spec["areas"], "sql": spec["sql"], "filas": len(rows), "truncado": truncated,
                           "total_s": round(time.perf_counter() - t0, 1)}, ensure_ascii=False))
    log.info("descarga de %d filas en %.1f s", len(rows), time.perf_counter() - t0)
    return Response(data, media_type=exportar.XLSX, headers={
        "Content-Disposition": f'attachment; filename="{exportar.filename(spec["dominio"])}"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.on_event("startup")
def warm_up() -> None:
    """Precarga el contexto, el reranker y el LLM con el prefijo del contexto (evita ~55 s en la 1.ª pregunta)."""
    def work():
        t0 = time.perf_counter()
        try:
            for d in enabled():
                # deja en la caché de Ollama el prefijo común del contexto (instrucciones y convenciones)
                areas = (next((a for a, t in d.areas.items() if t == "todas"), next(iter(d.areas))),) \
                    if d.restricted else None
                sql_path.chat([{"role": "system", "content": sql_path.system_prompt(d.key, areas)},
                               {"role": "user", "content": "Hola"}], num_predict=20)
                if d.has_docs:
                    route("¿Qué dice el manual?", d)
            if any(d.has_docs for d in enabled()):
                buscar.reranker()
            log.info("Precarga lista en %.0f s", time.perf_counter() - t0)
        except Exception:  # noqa: BLE001
            log.exception("Falló la precarga (el servicio sigue; la primera pregunta será lenta)")
    threading.Thread(target=work, daemon=True).start()
