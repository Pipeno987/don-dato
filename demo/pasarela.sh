#!/bin/sh
# Una conexión hacia Ollama (la llama ollama-gw, ver ajustes.yml): al de Docker si está corriendo («--profile
# ollama»); si no, al del equipo. Se decide en cada conexión para que se pueda cambiar sin reiniciar nada.
# Se prueba la conexión y no solo el nombre: hay routers que responden «sin error» a nombres que no existen.
destino=host.docker.internal
nc -z -w 1 ollama 11434 >/dev/null 2>&1 && destino=ollama
exec socat STDIO "TCP:$destino:11434"
