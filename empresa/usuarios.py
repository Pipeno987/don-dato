"""Crea en Open WebUI las personas de la hoja «Usuarios» de la ficha y las deja en sus áreas (se puede repetir).

A cada cuenta nueva le pone una clave al azar y la muestra una sola vez: no queda guardada en ningún archivo.
Si cambian las áreas de alguien en la ficha, también se le quitan las que ya no tiene. No borra cuentas.
"""

from __future__ import annotations

import os
import secrets

import httpx

from empresa import CompanyError, command

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # sin letras que se confundan al dictarlas


def new_password() -> str:
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))


def sync(users: list[dict], areas: list[str]) -> None:
    url = os.getenv("OPENWEBUI_URL") or f"http://localhost:{os.getenv('WEBUI_PORT', '3000')}"
    admin = os.environ["WEBUI_ADMIN_EMAIL"].lower()
    if any(u["correo"] == admin for u in users):
        raise CompanyError(f"{admin} es la cuenta del administrador: usa otro correo en la ficha")
    try:
        c = httpx.Client(base_url=url, timeout=60)
        r = c.post("/api/v1/auths/signin", json={"email": admin, "password": os.environ["WEBUI_ADMIN_PASSWORD"]})
        if r.status_code == 400:
            raise CompanyError("La clave del administrador en .env (WEBUI_ADMIN_PASSWORD) ya no es la del chat: "
                               "actualízala en .env")
        c.headers["Authorization"] = f"Bearer {r.raise_for_status().json()['token']}"
        groups = {g["name"]: g["id"] for g in c.get("/api/v1/groups/").raise_for_status().json()}
        missing = [a for a in areas if a not in groups]
        if missing:
            raise CompanyError(f"El área «{missing[0]}» todavía no existe en el chat: corre {command('cargar')}")
        members = {a: {u["id"] for u in c.post(f"/api/v1/groups/id/{groups[a]}/users").raise_for_status().json()}
                   for a in areas}
        existing = {u["email"].lower(): u for u in c.get("/api/v1/users/all").raise_for_status().json()["users"]}
        created = []
        for u in users:
            account = existing.get(u["correo"])
            if account is None:
                password = new_password()
                account = c.post("/api/v1/auths/add", json={"name": u["nombre"], "email": u["correo"],
                                                            "password": password, "role": "user"}).raise_for_status().json()
                created.append((u["correo"], password, u["areas"]))
            for a in areas:
                want, has = a in u["areas"], account["id"] in members[a]
                if want != has:
                    c.post(f"/api/v1/groups/id/{groups[a]}/users/{'add' if want else 'remove'}",
                           json={"user_ids": [account["id"]]}).raise_for_status()
                    if not created or created[-1][0] != u["correo"]:
                        print(f"  {u['correo']}: {'ahora está en' if want else 'ya no está en'} {a}")
    except httpx.HTTPError as e:
        raise CompanyError(f"El chat no respondió bien en {url} ({type(e).__name__}). ¿Está funcionando? "
                           "docker compose ps") from e
    if created:
        print("\nCuentas nuevas. Anota las claves ahora: no se vuelven a mostrar ni quedan guardadas.\n")
        for email, password, theirs in created:
            print(f"  {email:36} {password}   ({', '.join(theirs)})")
        print("\nPide a cada persona que la cambie al entrar: su nombre → Configuración → Cuenta.")
    else:
        print("No hay cuentas nuevas.")
    listed = {u["correo"] for u in users}
    others = sorted(e for e, u in existing.items() if e not in listed and u.get("role") != "admin"
                    and any(u["id"] in m for m in members.values()))
    if others:
        print(f"\nTienen acceso y no están en la ficha: {', '.join(others)}. Si ya no trabajan contigo, bórralas en el "
              "panel de administración del chat.")
