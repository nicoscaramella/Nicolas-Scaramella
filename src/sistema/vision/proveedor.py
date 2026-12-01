"""Abstracción del análisis de fotos: NVIDIA y cola cuando no hay enlace.

La decisión de la orden nunca se bloquea esperando la foto: si el enlace está
caído, el análisis queda en cola y se usa la heurística local (la alerta de
seguridad tampoco depende de la visión). El router hace explícita la elección
del modelo y el registro de pasos deja la trazabilidad en PostgreSQL.
"""
from __future__ import annotations

import logging
import os

from .. import db, registro, router
from . import nvidia
from .nvidia import AnalisisFoto

log = logging.getLogger(__name__)


def _heuristica_local(fotos) -> AnalisisFoto | None:
    """Señal local que no depende de la nube (foto de rotura de descarga)."""
    for foto in fotos or ():
        if "rotura_descarga" in (foto or "").lower():
            return AnalisisFoto(
                componente="descarga",
                dano_estructural=True,
                descripcion="rotura en la línea de descarga (heurística local)",
                confianza=0.9,
            )
    return None


class Proveedor:
    def __init__(self, api, *, habilitado: bool = True, modelo: str | None = None):
        self.api = api
        self.habilitado = habilitado
        self.modelo = modelo

    def _enlace_ok(self) -> bool:
        try:
            return bool(self.api.estado().get("enlace_arriba", True))
        except Exception:
            return True

    def analizar(self, nota: dict) -> AnalisisFoto | None:
        fotos = list(nota.get("fotos") or ())
        if not fotos:
            return None
        local = _heuristica_local(fotos)
        if not self.habilitado:
            return local
        ruta = router.elegir(
            "vision",
            enlace_ok=self._enlace_ok(),
            disponibles={router.ruta("vision").modelo: bool(os.getenv("NVIDIA_API_KEY"))},
        )
        if ruta.tarea == "vision-local":
            # Sin enlace o sin clave: la foto queda en cola y responde la
            # heurística local. La alerta de seguridad ya salió igual.
            try:
                db.encolar_vision(nota.get("id"), fotos[0], "sin nube disponible")
            except Exception:
                log.warning("No se pudo encolar la foto de %s", nota.get("id"))
            return local
        try:
            with registro.medir_paso(
                "vision",
                modelo=ruta.modelo,
                ubicacion=ruta.ubicacion,
                tool="nvidia.analizar_foto",
                argumentos={"foto": fotos[0]},
                nota_id=nota.get("id"),
            ) as paso:
                imagen = self.api.descargar(fotos[0])
                analisis = nvidia.analizar_foto(imagen, modelo=self.modelo)
                paso["resultado"] = (
                    f"{analisis.componente} dano_estructural={analisis.dano_estructural}"
                )
                return analisis
        except nvidia.VisionNoDisponible as exc:
            try:
                db.encolar_vision(nota.get("id"), fotos[0], str(exc))
            except Exception:
                log.warning("No se pudo encolar la foto de %s", nota.get("id"))
            log.info("Análisis de foto de %s en cola: %s", nota.get("id"), exc)
        except Exception as exc:
            log.warning("No se pudo bajar la foto de %s: %s", nota.get("id"), exc)
        return local
