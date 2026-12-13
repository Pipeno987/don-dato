"""¿Cuánto espera cada persona cuando varias preguntan a la vez? (Fase 5)

Para 1, 2 y 3 personas simultáneas, cada una hace una pregunta distinta desde Open WebUI (con la cuenta de
analista) y se mide cuánto tarda su respuesta. Se repite con preguntas de cifras y con una mezcla de cifras y
documentos. El asistente atiende de a una pregunta, así que la espera crece con la fila.

Uso:  uv run python -m eval.concurrencia        (~5 min)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import httpx

from eval.chat import ask, login

CIFRAS = ["¿Cuántas personas se censaron en Chile en 2024?",
          "¿Cuántas mujeres fueron censadas?",
          "¿Cuántos hogares hay en Chile?"]
MEZCLA = ["¿Cuántas personas viven en la comuna de Temuco?",
          "¿Qué se entiende por residencia habitual?",
          "¿Cuántas personas tienen 65 años o más?"]


def round_(base: httpx.Client, questions: list[str]) -> list[float]:
    # Una sesión por persona simulada, con el mismo token (Open WebUI limita los inicios de sesión: 15 cada 3 min)
    clients = [httpx.Client(base_url=base.base_url, headers=base.headers, timeout=900) for _ in questions]
    with ThreadPoolExecutor(len(questions)) as pool:
        futures = [pool.submit(ask, c, q) for c, q in zip(clients, questions)]
        return sorted(f.result()[1] for f in futures)


def main() -> None:
    base = login("PRUEBA_ANALISTA")
    ask(base, CIFRAS[0])  # calienta la caché
    print("| Tipo | Personas a la vez | Espera de cada una (s) | La última espera |")
    print("|---|---|---|---|")
    for name, questions in (("Cifras", CIFRAS), ("Cifras + documentos", MEZCLA)):
        for n in (1, 2, 3):
            waits = round_(base, questions[:n])
            print(f"| {name} | {n} | {' · '.join(f'{w:.0f}' for w in waits)} | {waits[-1]:.0f} s |", flush=True)


if __name__ == "__main__":
    main()
