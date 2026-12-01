"""Registro de cada paso del sistema (F · trazabilidad, E3 · 4.4).

Cada paso queda en PostgreSQL con tarea, modelo, herramienta, argumentos,
tokens, costo y duración, para poder consultarlo después. El registro nunca
bloquea ni rompe el flujo: si la base falla, se loguea y se sigue.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from . import db

log = logging.getLogger(__name__)

# Si la base no responde (corte de luz), no se reintenta en cada paso: se
# silencia el registro unos segundos para no demorar el parte ni la alerta.
_silenciado_hasta = 0.0


@contextmanager
def medir_paso(
    tarea: str,
    *,
    modelo: str | None = None,
    ubicacion: str | None = None,
    tool: str | None = None,
    argumentos: dict | None = None,
    nota_id: str | None = None,
    orden_id: str | None = None,
    correlation_id: str | None = None,
):
    """Mide un paso y lo registra al salir (también si falla).

    Uso::

        with registro.medir_paso("transcripcion", modelo=..., nota_id=nid) as paso:
            texto = asr().transcribir(audio)
            paso["resultado"] = f"{len(texto)} caracteres"

    El diccionario que se entrega es donde el llamador completa resultado,
    tokens_entrada, tokens_salida y costo_usd.
    """
    info = {
        "resultado": None,
        "tokens_entrada": 0,
        "tokens_salida": 0,
        "costo_usd": 0.0,
        "error": None,
    }
    inicio = time.perf_counter()
    try:
        yield info
    except Exception as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        duracion = round(time.perf_counter() - inicio, 4)
        resultado = info.get("error") or info.get("resultado")
        global _silenciado_hasta
        if time.monotonic() >= _silenciado_hasta:
            try:
                db.registrar_paso(
                    tarea=tarea,
                    modelo=modelo,
                    ubicacion=ubicacion,
                    tool=tool,
                    argumentos=argumentos,
                    tokens_entrada=info["tokens_entrada"],
                    tokens_salida=info["tokens_salida"],
                    costo_usd=info["costo_usd"],
                    duracion_s=duracion,
                    resultado=(str(resultado)[:500] if resultado is not None else None),
                    nota_id=nota_id,
                    orden_id=orden_id,
                    correlation_id=correlation_id,
                )
            except Exception:
                _silenciado_hasta = time.monotonic() + 30
                log.warning("No se pudo registrar el paso %s", tarea, exc_info=True)
