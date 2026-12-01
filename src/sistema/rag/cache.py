"""Clave de caché para consultas al corpus (E3 · 4.4).

La misma pregunta formulada dos veces (mismo texto salvo mayúsculas, acentos,
puntuación o espacios) devuelve la respuesta cacheada sin volver a llamar al
LLM. Es reducción de contexto y de costo: una consulta repetida cuesta 0
tokens.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata


def normalizar_pregunta(pregunta: str) -> str:
    t = unicodedata.normalize("NFKD", (pregunta or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9ñ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def clave_cache(pregunta: str) -> str:
    """SHA-256 de la pregunta normalizada (estable entre corridas)."""
    return hashlib.sha256(normalizar_pregunta(pregunta).encode("utf-8")).hexdigest()
