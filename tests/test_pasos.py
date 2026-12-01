"""E3 · persistencia de pasos y caché en PostgreSQL."""

import uuid

import pytest

from sistema import db


def _db():
    try:
        db.init_db()
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"PostgreSQL no disponible: {exc}")


def test_paso_se_registra_y_se_consulta():
    _db()
    nota = f"NOTA-TEST-{uuid.uuid4().hex[:8]}"
    db.registrar_paso(
        "transcripcion", modelo="faster-whisper-small", ubicacion="planta",
        tool="faster-whisper", argumentos={"bytes": 10}, duracion_s=0.5,
        resultado="ok", nota_id=nota,
    )
    filas = db.pasos_recientes(nota_id=nota)
    assert filas
    assert filas[0]["tarea"] == "transcripcion"
    assert filas[0]["argumentos"] == {"bytes": 10}
    assert filas[0]["duracion_s"] == pytest.approx(0.5)


def test_cache_guarda_y_devuelve():
    _db()
    clave = f"test-{uuid.uuid4().hex}"
    salida = {"texto": "respuesta", "citas": ["MBP-4 §11.1"], "suficiente": True,
              "generado_por": "ministral-3:3b"}
    assert db.cache_obtener(clave) is None
    db.cache_guardar(clave, "¿qué pasa?", salida)
    recuperada = db.cache_obtener(clave)
    assert recuperada is not None
    assert recuperada["texto"] == "respuesta"
    assert recuperada["citas"] == ["MBP-4 §11.1"]
    # El segundo acceso marca un uso.
    db.cache_obtener(clave)
