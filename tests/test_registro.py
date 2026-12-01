"""E3 · registro de pasos: mide y nunca rompe el flujo."""

import pytest

from sistema import registro


def test_registra_duracion_y_resultado(monkeypatch):
    capturado = {}

    def falso(**kwargs):
        capturado.update(kwargs)

    monkeypatch.setattr(registro.db, "registrar_paso", falso)
    with registro.medir_paso("transcripcion", modelo="m", nota_id="N-1") as paso:
        paso["resultado"] = "ok"
    assert capturado["tarea"] == "transcripcion"
    assert capturado["resultado"] == "ok"
    assert capturado["duracion_s"] >= 0
    assert capturado["nota_id"] == "N-1"


def test_registra_el_error_y_lo_propaga(monkeypatch):
    capturado = {}
    monkeypatch.setattr(registro.db, "registrar_paso",
                        lambda **kwargs: capturado.update(kwargs))
    with pytest.raises(ValueError):
        with registro.medir_paso("analisis", modelo="m"):
            raise ValueError("falló")
    assert "ValueError" in capturado["resultado"]


def test_si_la_base_falla_no_rompe(monkeypatch):
    monkeypatch.setattr(registro.db, "registrar_paso",
                        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("db")))
    with registro.medir_paso("cierre", modelo="m") as paso:
        paso["resultado"] = "ok"



def test_el_cooldown_no_traga_la_excepcion(monkeypatch):
    """Aunque la base esté caída, la excepción del paso tiene que propagarse."""
    monkeypatch.setattr(registro.db, "registrar_paso",
                        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("db")))
    with pytest.raises(ValueError):
        with registro.medir_paso("alerta", modelo="m"):
            raise ValueError("falló el paso")
