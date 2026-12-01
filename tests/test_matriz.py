"""E3 · los datasets de la matriz existen y tienen la forma esperada."""

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DATOS = RAIZ / "evaluacion" / "datasets"


def _jsonl(nombre):
    return [json.loads(l) for l in (DATOS / nombre).read_text(encoding="utf-8").splitlines() if l.strip()]


def test_dataset_de_analisis():
    casos = _jsonl("analisis.jsonl")
    assert len(casos) >= 8
    for c in casos:
        assert {"id", "equipo", "resumen", "esperado_falla"} <= set(c)


def test_dataset_de_respuestas():
    casos = _jsonl("respuestas.jsonl")
    assert len(casos) >= 10
    assert {"confirmacion", "correccion", "no_entendi"} <= {c["tipo"] for c in casos}


def test_cierres_de_ejemplo():
    casos = json.loads((DATOS / "cierres_ejemplo.json").read_text(encoding="utf-8"))
    assert len(casos) == 12
    assert {c["estado"] for c in casos} == {"Observada", "Certificada"}
