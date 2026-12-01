"""E3 · caché de consultas: misma pregunta -> misma clave."""

from sistema.rag.cache import clave_cache, normalizar_pregunta


def test_normaliza_mayusculas_acentos_y_puntuacion():
    a = normalizar_pregunta("¿Qué se hace con la cola cuando se corta el enlace?")
    b = normalizar_pregunta("que se hace con la cola, cuando se corta el enlace")
    assert a == b


def test_la_misma_pregunta_da_la_misma_clave():
    assert clave_cache("¿Qué pasa con el enlace?") == clave_cache("que pasa con el enlace")


def test_preguntas_distintas_dan_claves_distintas():
    assert clave_cache("cola sin enlace") != clave_cache("cola con enlace")
