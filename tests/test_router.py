"""E3 · router explícito: local primero, nube con fallback."""

from sistema import router


def test_las_tareas_criticas_son_locales():
    for tarea in ("transcripcion", "extraccion", "alerta", "analisis", "cierre"):
        r = router.ruta(tarea)
        assert r.ubicacion == "planta"
        assert r.critica is True


def test_vision_cae_a_local_sin_enlace():
    r = router.elegir("vision", enlace_ok=False)
    assert r.tarea == "vision-local"
    assert r.modelo == "heuristica-local"


def test_vision_cae_a_local_sin_clave():
    r = router.elegir(
        "vision",
        enlace_ok=True,
        disponibles={router.ruta("vision").modelo: False},
    )
    assert r.tarea == "vision-local"


def test_vision_usa_nube_con_enlace_y_clave():
    r = router.elegir(
        "vision",
        enlace_ok=True,
        disponibles={router.ruta("vision").modelo: True},
    )
    assert r.tarea == "vision"
    assert r.ubicacion == "nube"


def test_consulta_cae_a_plantilla_sin_llm():
    r = router.elegir(
        "consulta",
        disponibles={router.ruta("consulta").modelo: False},
    )
    assert r.tarea == "plantilla"


def test_las_rutas_sin_fallback_no_cambian():
    assert router.elegir("transcripcion", enlace_ok=False).modelo == "faster-whisper-small"
    assert router.elegir("alerta", enlace_ok=False).modelo == "reglas-s1-s4"


def test_tabla_y_degradaciones():
    tabla = router.tabla()
    assert any(f["tarea"] == "vision" for f in tabla)
    assert any(d["fallback"] == "vision-local" for d in router.degradaciones())
