"""RAG local: ingesta con enmascarado de datos personales, permisos por fragmento y búsqueda."""

from pathlib import Path

from dotenv import load_dotenv

# Debe cargarse antes de importar transformers/huggingface_hub: fija HF_HOME y el modo sin red.
ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
