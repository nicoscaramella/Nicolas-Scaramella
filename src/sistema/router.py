"""Router de modelos por tarea (Entrega 3 · 4.1–4.3).

La decisión de qué modelo atiende cada tarea es explícita y determinista: no la
toma un LLM. Cada tarea tiene una ruta preferida y, cuando corresponde, un
fallback local que se usa si la nube o el enlace no están disponibles.

Regla de oro del TP: el camino crítico (transcripción, extracción del parte,
alerta de seguridad, cierre) corre siempre en la PC de planta, aunque el
enlace esté caído. Solo la visión y el redactado opcional usan la nube.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

PLANTA = "planta"
NUBE = "nube"
HOST = "host"


@dataclass(frozen=True)
class Ruta:
    tarea: str
    modelo: str
    ubicacion: str
    fallback: str | None = None
    descripcion: str = ""
    critica: bool = False

    def usar_fallback(self) -> "Ruta":
        if not self.fallback:
            return self
        return RUTAS[self.fallback]

    def como_dict(self) -> dict:
        return asdict(self)


# La tabla es la fuente única de verdad del README y de la matriz de capacidades.
RUTAS: dict[str, Ruta] = {
    "transcripcion": Ruta(
        "transcripcion", "faster-whisper-small", PLANTA, None,
        "ASR local int8 en CPU; obligatorio sin enlace", critica=True,
    ),
    "extraccion": Ruta(
        "extraccion", "parser-determinista", PLANTA, None,
        "Nota -> FilaParte[] con números y unidades; 0 tokens", critica=True,
    ),
    "interpretacion": Ruta(
        "interpretacion", "tablet-determinista", PLANTA, None,
        "Respuestas del operador en lenguaje de campo -> correcciones", critica=True,
    ),
    "alerta": Ruta(
        "alerta", "reglas-s1-s4", PLANTA, None,
        "Detector de condiciones inseguras en código, sin nube", critica=True,
    ),
    "analisis": Ruta(
        "analisis", "mbp4-historial", PLANTA, None,
        "Causas MBP-4 §6 + patrones del historial; el LLM solo redacta", critica=True,
    ),
    "vision": Ruta(
        "vision", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", NUBE,
        "vision-local", "VLM para daño estructural; sin enlace se encola",
    ),
    "vision-local": Ruta(
        "vision-local", "heuristica-local", PLANTA, None,
        "Señal local de rotura de descarga; no depende del enlace", critica=True,
    ),
    "cierre": Ruta(
        "cierre", "parser-determinista", PLANTA, None,
        "Parte de cierre y comparación contra la orden", critica=True,
    ),
    "consulta": Ruta(
        "consulta", "ministral-3:3b", HOST, "plantilla",
        "Redactado opcional de consultas RAG; el retrieval es local",
    ),
    "plantilla": Ruta(
        "plantilla", "plantilla-determinista", PLANTA, None,
        "Respuesta de evidencia sin LLM (fallback degradado)", critica=True,
    ),
}


def ruta(tarea: str) -> Ruta:
    return RUTAS[tarea]


def elegir(
    tarea: str,
    *,
    enlace_ok: bool = True,
    disponibles: dict[str, bool] | None = None,
) -> Ruta:
    """Ruta efectiva según enlace y disponibilidad del modelo.

    disponibles mapea nombre de modelo -> bool (p. ej. si Ollama tiene el
    modelo o si hay NVIDIA_API_KEY). Si la ruta preferida no está disponible o
    vive en la nube con el enlace caído, se usa el fallback local.
    """
    preferida = RUTAS[tarea]
    disponibles = disponibles or {}
    if not preferida.fallback:
        return preferida
    if preferida.ubicacion == NUBE and not enlace_ok:
        return preferida.usar_fallback()
    if disponibles.get(preferida.modelo) is False:
        return preferida.usar_fallback()
    return preferida


def tabla() -> list[dict]:
    """Filas para documentación y para la matriz de capacidades."""
    return [r.como_dict() for r in RUTAS.values() if r.tarea != "vision-local"]


def degradaciones() -> list[dict]:
    """Rutas que pueden caer a un fallback (para la tabla del README)."""
    return [
        {
            "tarea": r.tarea,
            "preferida": r.modelo,
            "ubicacion": r.ubicacion,
            "fallback": r.fallback,
        }
        for r in RUTAS.values()
        if r.fallback
    ]
