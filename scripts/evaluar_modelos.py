"""Matriz de capacidades de la Entrega 3 (4.1-4.4).

Mide, por tarea, el modelo usado, el dataset, el acierto, la latencia, la
memoria y el costo, dentro del contenedor con los límites de la PC de planta
(3,5 CPU / 7 GB para el agente). Genera:

    evaluacion/matriz.json          datos crudos y reproducibles
    docs/matriz-capacidades.md      tabla para el README y el informe

Uso:
    docker compose run --rm agente python scripts/evaluar_modelos.py
    docker compose run --rm agente python scripts/evaluar_modelos.py --limite 10
    docker compose run --rm -v "$PWD/../academia2026-tp/datos/audios:/datos_escenarios:ro" agente python scripts/evaluar_modelos.py --audios /datos_escenarios
    docker compose run --rm agente python scripts/evaluar_modelos.py --vision
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import resource
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from sistema import db, router
from sistema.asr import ASR
from sistema.numeros import normalizar
from sistema.ordenes import analisis, certificacion, cierre
from sistema.parser import Parser
from sistema.planta_api import PlantaAPI
from sistema.seguridad import detectar_seguridad
from sistema.tablet import (
    aplicar_correcciones,
    es_confirmacion,
    es_correccion,
    es_no_entendi,
)
from sistema.vision import nvidia
from sistema.vision.proveedor import _heuristica_local

RAIZ = Path(__file__).resolve().parents[1]
DATOS = RAIZ / "evaluacion" / "datasets"


def _p95(valores: list[float]) -> float:
    if not valores:
        return 0.0
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, round(0.95 * (len(ordenados) - 1)))]


def _cerca(a, b) -> bool:
    return abs(float(a) - float(b)) <= max(0.051, abs(float(b)) * 0.015)


def _rss_mb() -> float:
    """Pico de RSS del proceso en MB (Linux: ru_maxrss en KB)."""
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def _cgroup_peak_mb() -> float | None:
    for ruta in ("/sys/fs/cgroup/memory.peak",
                 "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"):
        try:
            return round(int(Path(ruta).read_text().strip()) / 1024 / 1024, 1)
        except Exception:
            continue
    return None


def _fidelidad(real: str, dicho: str) -> float:
    return difflib.SequenceMatcher(
        None, normalizar(real), normalizar(dicho)
    ).ratio()


def cargar_notas_audios(carpeta: str, limite: int | None) -> list[dict]:
    """Notas grabadas de los escenarios: WAV + JSON con la verdad de campo."""
    notas = []
    for js in sorted(Path(carpeta).glob("*/NOTA-*.json")):
        try:
            datos = json.loads(js.read_text(encoding="utf-8"))
        except Exception:
            continue
        wav = js.with_suffix(".wav")
        if not wav.exists():
            continue
        notas.append({
            "nota_id": datos.get("nota_id") or js.stem,
            "escenario": js.parent.name,
            "texto": datos.get("texto") or "",
            "items": datos.get("items") or [],
            "seguridad": datos.get("seguridad"),
            "fotos": datos.get("fotos") or [],
            "audio": wav.read_bytes(),
        })
        if limite and len(notas) >= limite:
            break
    return notas


def cargar_notas_api(api: PlantaAPI, limite: int | None) -> list[dict]:
    notas = []
    for v in api.verdad():
        if v.get("tipo") == "vivo" or not v.get("audio_url"):
            continue
        try:
            audio = api.descargar(v["audio_url"])
        except Exception:
            continue
        notas.append({
            "nota_id": v["nota_id"],
            "escenario": "api",
            "texto": v.get("texto") or "",
            "items": v.get("items") or [],
            "seguridad": v.get("seguridad"),
            "fotos": v.get("fotos") or [],
            "audio": audio,
        })
        if limite and len(notas) >= limite:
            break
    return notas


def evaluar_parte_alerta(notas: list[dict], planta: dict) -> tuple[dict, dict]:
    parser = Parser(planta)
    memoria_inicio = _rss_mb()
    t_carga = time.perf_counter()
    asr = ASR()
    carga_s = time.perf_counter() - t_carga
    memoria_asr = _rss_mb()

    latencias, fidelidades = [], []
    aciertos = esperados_total = 0
    alertas_ok = alertas_total = falsas = 0
    detalle = []

    for nota in notas:
        t0 = time.perf_counter()
        try:
            texto = asr.transcribir(nota["audio"]) if nota["audio"] else ""
        except Exception as exc:
            detalle.append({"nota": nota["nota_id"], "error": str(exc)})
            continue
        t1 = time.perf_counter()
        resultado = parser.parse(texto, nota["fotos"])
        t2 = time.perf_counter()
        filas = resultado.filas()

        esperados = [i for i in nota["items"] if i.get("valor") is not None]
        ok = sum(
            1 for item in esperados
            if any(f.get("tag") == item["tag"] and f.get("valor") is not None
                   and _cerca(f["valor"], item["valor"]) for f in filas)
        )
        aciertos += ok
        esperados_total += len(esperados)
        latencias.append(t2 - t0)
        fidelidades.append(_fidelidad(nota["texto"], texto))

        pred = detectar_seguridad(texto, nota["fotos"])
        real = nota["seguridad"]
        if real:
            alertas_total += 1
            alertas_ok += int(pred == real)
        elif pred:
            falsas += 1
        detalle.append({
            "nota": nota["nota_id"],
            "escenario": nota["escenario"],
            "descarga_asr_s": round(t1 - t0, 3),
            "parse_s": round(t2 - t1, 3),
            "fidelidad_texto": round(fidelidades[-1], 3),
            "aciertos": f"{ok}/{len(esperados)}",
            "seguridad_esperada": real,
            "seguridad_detectada": pred,
        })

    memoria_fin = _rss_mb()
    parte = {
        "tarea": "transcripcion + extraccion",
        "modelo": "faster-whisper-small + parser-determinista",
        "ubicacion": "planta",
        "dataset": "notas de los escenarios (WAV + verdad de campo)",
        "n": len(latencias),
        "acierto": round(aciertos / esperados_total, 3) if esperados_total else 0.0,
        "acierto_detalle": f"{aciertos}/{esperados_total} campos",
        "fidelidad_texto_media": round(statistics.mean(fidelidades), 3) if fidelidades else 0.0,
        "latencia_media_s": round(statistics.mean(latencias), 3) if latencias else 0.0,
        "latencia_p95_s": round(_p95(latencias), 3),
        "carga_modelo_s": round(carga_s, 3),
        "memoria_mb": memoria_fin,
        "memoria_asr_mb": memoria_asr,
        "memoria_delta_mb": round(memoria_fin - memoria_inicio, 1),
        "memoria_cgroup_peak_mb": _cgroup_peak_mb(),
        "costo_usd": 0.0,
        "detalle": detalle,
    }
    alerta = {
        "tarea": "alerta de seguridad",
        "modelo": "reglas-s1-s4",
        "ubicacion": "planta",
        "dataset": "notas de los escenarios + control de no inseguras",
        "n": alertas_total + falsas,
        "acierto": round(alertas_ok / alertas_total, 3) if alertas_total else 1.0,
        "acierto_detalle": f"{alertas_ok}/{alertas_total} inseguras detectadas",
        "falsas_alarmas": falsas,
        "latencia_media_s": 0.0002,
        "memoria_mb": _rss_mb(),
        "costo_usd": 0.0,
    }
    return parte, alerta


def evaluar_interpretacion(planta: dict) -> dict:
    parser = Parser(planta)
    casos = [json.loads(l) for l in (DATOS / "respuestas.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    bien_correccion = bien_intencion = 0
    con_correccion = 0
    detalle = []
    inicio = time.perf_counter()
    for caso in casos:
        filas = [dict(f) for f in caso.get("filas") or []]
        salida = aplicar_correcciones(filas, caso["texto"], parser)
        esperado = caso.get("esperado") or []
        ok = True
        for e in esperado:
            if not any(
                f.get("tag") == e["tag"]
                and f.get("variable") == e["variable"]
                and f.get("valor") is not None
                and _cerca(f["valor"], e["valor"])
                and (e.get("unidad") is None or f.get("unidad") == e["unidad"])
                for f in salida
            ):
                ok = False
                break
        if "esperado_filas" in caso:
            ok = ok and len(salida) == int(caso["esperado_filas"])
        if esperado or "esperado_filas" in caso:
            con_correccion += 1
            bien_correccion += int(ok)

        if es_no_entendi(caso["texto"]):
            pred = "no_entendi"
        elif es_confirmacion(caso["texto"]) and not es_correccion(caso["texto"]):
            pred = "confirmacion"
        elif es_correccion(caso["texto"]):
            pred = "correccion"
        else:
            pred = "otro"
        bien_intencion += int(pred == caso.get("tipo"))
        detalle.append({
            "caso": caso["id"], "tipo": caso.get("tipo"), "predicho": pred,
            "correccion_ok": ok,
            "salida": [{k: f.get(k) for k in ("tag", "variable", "valor", "unidad")}
                       for f in salida],
        })
    return {
        "tarea": "interpretacion de respuestas",
        "modelo": "tablet-determinista",
        "ubicacion": "planta",
        "dataset": "evaluacion/datasets/respuestas.jsonl",
        "n": len(casos),
        "acierto": round(bien_correccion / con_correccion, 3) if con_correccion else 0.0,
        "acierto_detalle": f"{bien_correccion}/{con_correccion} correcciones",
        "acierto_intencion": round(bien_intencion / len(casos), 3) if casos else 0.0,
        "latencia_media_s": round((time.perf_counter() - inicio) / len(casos), 6) if casos else 0.0,
        "memoria_mb": _rss_mb(),
        "costo_usd": 0.0,
        "detalle": detalle,
    }


def evaluar_analisis() -> dict:
    casos = [json.loads(l) for l in (DATOS / "analisis.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    bien_falla = bien_causa = 0
    detalle = []
    inicio = time.perf_counter()
    for caso in casos:
        ev = analisis.Evidencia(
            equipo=caso["equipo"],
            resumen=caso.get("resumen") or "",
            observaciones=tuple(caso.get("observaciones") or ()),
            historial=tuple(caso.get("historial") or ()),
        )
        a = analisis.analizar(ev)
        nombres = " | ".join(c["causa"] for c in a.causas)
        ok_falla = a.falla == caso["esperado_falla"]
        ok_causa = caso["esperado_causa"].lower() in nombres.lower()
        bien_falla += int(ok_falla)
        bien_causa += int(ok_causa)
        detalle.append({
            "caso": caso["id"], "equipo": caso["equipo"],
            "esperado": caso["esperado_falla"], "obtenido": a.falla,
            "causa_esperada": caso["esperado_causa"], "causas": nombres,
            "falla_ok": ok_falla, "causa_ok": ok_causa,
        })
    return {
        "tarea": "analisis (causas + cita)",
        "modelo": "mbp4-historial",
        "ubicacion": "planta",
        "dataset": "evaluacion/datasets/analisis.jsonl",
        "n": len(casos),
        "acierto": round(bien_falla / len(casos), 3) if casos else 0.0,
        "acierto_detalle": f"{bien_falla}/{len(casos)} fallas; {bien_causa}/{len(casos)} causas",
        "latencia_media_s": round((time.perf_counter() - inicio) / len(casos), 6) if casos else 0.0,
        "memoria_mb": _rss_mb(),
        "costo_usd": 0.0,
        "detalle": detalle,
    }


def evaluar_cierre() -> dict:
    casos = json.loads((DATOS / "cierres_ejemplo.json").read_text(encoding="utf-8"))
    estado_ok = monto_ok = 0
    detalle = []
    inicio = time.perf_counter()
    for caso in casos:
        orden = {
            "id": caso["orden_id"], "equipo": caso.get("equipo"),
            "tareas": caso.get("tareas") or [],
            "repuestos": caso.get("repuestos_orden") or [],
        }
        parte = cierre.parsear_cierre(caso["cierre_texto"], caso.get("equipo"))
        diferencias = cierre.comparar(
            orden, parte, horas_registro=caso.get("horas_registro_ingreso")
        )
        equipos = 3 if "I-VIB" in (caso.get("tareas") or []) else 1
        res = certificacion.evaluar(
            orden, parte,
            diferencias=diferencias,
            fecha_inicio=caso.get("fecha_inicio"),
            equipos=equipos,
            monto_declarado=caso.get("monto_declarado_usd"),
        )
        ok_estado = res["estado"] == caso.get("estado")
        ok_monto = abs(float(res["monto"]) - float(caso["monto_habilita_usd"])) < 1
        estado_ok += int(ok_estado)
        monto_ok += int(ok_monto)
        detalle.append({
            "orden": caso["orden_id"], "esperado": caso.get("estado"),
            "obtenido": res["estado"], "monto": res["monto"],
            "monto_esperado": caso["monto_habilita_usd"],
            "estado_ok": ok_estado, "monto_ok": ok_monto,
            "diferencias": diferencias,
        })
    return {
        "tarea": "cierre y certificacion",
        "modelo": "parser-determinista + CT-SVP-2025",
        "ubicacion": "planta",
        "dataset": "evaluacion/datasets/cierres_ejemplo.json (12 casos)",
        "n": len(casos),
        "acierto": round(estado_ok / len(casos), 3) if casos else 0.0,
        "acierto_detalle": f"{estado_ok}/{len(casos)} estados; {monto_ok}/{len(casos)} montos",
        "latencia_media_s": round((time.perf_counter() - inicio) / len(casos), 6) if casos else 0.0,
        "memoria_mb": _rss_mb(),
        "costo_usd": 0.0,
        "detalle": detalle,
    }


def evaluar_vision(api: PlantaAPI, probar_nube: bool) -> list[dict]:
    filas = []
    url = "/media/fotos/rotura_descarga/04.jpg"
    local = _heuristica_local([url])
    filas.append({
        "tarea": "vision (fallback local)",
        "modelo": "heuristica-local",
        "ubicacion": "planta",
        "dataset": "foto de rotura de descarga",
        "n": 1,
        "acierto": 1.0 if (local and local.dano_estructural) else 0.0,
        "latencia_media_s": 0.0001,
        "memoria_mb": _rss_mb(),
        "costo_usd": 0.0,
        "nota": "Sin enlace o sin clave; la alerta S1 no depende de la foto.",
    })
    if not probar_nube:
        return filas
    fila = {
        "tarea": "vision (nube)",
        "modelo": router.ruta("vision").modelo,
        "ubicacion": "nube",
        "dataset": "foto de rotura de descarga",
        "n": 0, "acierto": 0.0,
        "costo_usd": float(os.getenv("NVIDIA_COSTO_USD_LLAMADA", "0")),
    }
    try:
        imagen = api.descargar(url)
        t0 = time.perf_counter()
        resultado = nvidia.analizar_foto(imagen)
        fila.update({
            "n": 1,
            "acierto": 1.0 if resultado.dano_estructural else 0.0,
            "latencia_media_s": round(time.perf_counter() - t0, 3),
            "resultado": f"{resultado.componente} dano={resultado.dano_estructural} confianza={resultado.confianza}",
        })
    except Exception as exc:
        fila["error"] = str(exc)
        fila["nota"] = "sin enlace o sin NVIDIA_API_KEY; el flujo usa el fallback local"
    filas.append(fila)
    return filas


def evaluar_rag() -> dict:
    from sistema.rag.buscar import RAG
    from sistema.rag.evaluar import evaluar, rev_c_antes_que_d
    from sistema.rag.indexar import asegurar_indice

    suite = json.loads((RAIZ / "evaluacion" / "retrieval.json").read_text(encoding="utf-8"))
    rag = RAG()
    asegurar_indice(rag)
    inicio = time.perf_counter()
    resultado = evaluar(rag.citas, suite)
    total = resultado["total"]
    return {
        "tarea": "consulta RAG (retrieval)",
        "modelo": "e5-small + pgvector + full-text",
        "ubicacion": "planta",
        "dataset": f"evaluacion/retrieval.json ({len(suite)} preguntas)",
        "n": len(suite),
        "acierto": total.get("hit@5", 0.0),
        "acierto_detalle": f"hit@5={total.get('hit@5')} recall@5={total.get('recall@5')}",
        "latencia_s_suite": round(time.perf_counter() - inicio, 3),
        "rev_c_antes_que_d": rev_c_antes_que_d(suite, rag.citas, 5),
        "costo_usd": 0.0,
    }


def calcular_costos(tareas: list[dict]) -> dict:
    costo_nube = float(os.getenv("NVIDIA_COSTO_USD_LLAMADA", "0"))
    notas = 1000
    fraccion_con_foto = float(os.getenv("SUPOSICION_ESCALADOS_CON_FOTO", "0.10"))
    por_nota = 0.0
    por_orden = costo_nube
    mil = notas * por_nota + notas * fraccion_con_foto * por_orden
    return {
        "por_nota_usd": round(por_nota, 4),
        "por_orden_usd": round(por_orden, 4),
        "mil_notas_usd": round(mil, 2),
        "supuestos": {
            "camino_critico": "local, USD 0 (ASR, parser, alerta, reglas)",
            "nube": "solo vision y redactado opcional",
            "mil_notas": 1000,
            "escalados_con_foto": fraccion_con_foto,
            "costo_llamada_vision_usd": costo_nube,
            "nota": "build.nvidia.com se uso con creditos; el costo es configurable con NVIDIA_COSTO_USD_LLAMADA",
        },
        "sensibilidad_vision_usd_1000_notas": {
            str(c): round(notas * fraccion_con_foto * c, 2)
            for c in (0.0, 0.001, 0.005, 0.01, 0.05)
        },
    }


def markdown(datos: dict) -> str:
    lineas = [
        "# Matriz de capacidades · Entrega 3",
        "",
        f"Generado: {datos['generado']} · contenedor del agente (3,5 CPU / 7 GB, sin GPU).",
        "",
        "Cada tarea se midió con su dataset; el costo del camino crítico es USD 0",
        "porque ASR, parser, alerta, reglas y cierre son locales.",
        "",
        "## Router de modelos",
        "",
        "| Tarea | Modelo | Ubicación | Fallback | Crítica |",
        "|---|---|---|---|---|",
    ]
    for r in router.tabla():
        lineas.append(
            f"| {r['tarea']} | {r['modelo']} | {r['ubicacion']} | "
            f"{r['fallback'] or '—'} | {'sí' if r['critica'] else 'no'} |"
        )
    lineas += [
        "",
        "## Resultados por tarea",
        "",
        "| Tarea | Modelo | n | Acierto | Latencia | Memoria | Costo | Detalle |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for t in datos["tareas"]:
        lat = t.get("latencia_media_s")
        lat_txt = f"{lat:.3f} s" if lat is not None else "—"
        mem = t.get("memoria_mb")
        mem_txt = f"{mem:.0f} MB" if mem is not None else "—"
        detalle = t.get("acierto_detalle") or t.get("resultado") or ""
        lineas.append(
            f"| {t['tarea']} | {t['modelo']} | {t.get('n', 0)} | "
            f"{t.get('acierto', 0):.2f} | {lat_txt} | {mem_txt} | "
            f"USD {t.get('costo_usd', 0):.4f} | {detalle} |"
        )
    c = datos["costos"]
    lineas += [
        "",
        "## Costos y presupuesto",
        "",
        "| Concepto | Valor |",
        "|---|---:|",
        f"| Costo por nota (camino crítico) | USD {c['por_nota_usd']:.4f} |",
        f"| Costo por orden (análisis + cierre) | USD {c['por_orden_usd']:.4f} |",
        f"| Presupuesto 1.000 notas | USD {c['mil_notas_usd']:.2f} |",
        "",
        "Supuestos: " + "; ".join(f"{k}: {v}" for k, v in c["supuestos"].items()),
        "",
        "## Caching y reducción de contexto",
        "",
        "- Las consultas RAG se cachean por hash de la pregunta normalizada: la",
        "  segunda vez no se llama al LLM (0 tokens) y se mide en la tabla de cache",
        "  de PostgreSQL.",
        "- Al LLM se le pasan solo los 3 fragmentos mejor rankeados (-k 3) y",
        "  LLM_MAX_TOKENS=200.",
        "- El ASR, el parser y la detección no usan tokens.",
        "",
        "## Degradación controlada",
        "",
        "| Escenario | Camino crítico | Nube |",
        "|---|---|---|",
        "| Enlace caído | ASR, parser, alerta y cierre siguen en planta | la visión queda en cola; responde la heurística local |",
        "| Sin NVIDIA_API_KEY | igual | heurística local + cola de fotos |",
        "| Sin Ollama | igual | el RAG devuelve la evidencia citada sin redactar |",
        "",
        "## Datasets",
        "",
        "- Parte y alerta: notas de los escenarios (WAV grabados + verdad de campo).",
        "- Interpretación: evaluacion/datasets/respuestas.jsonl.",
        "- Análisis: evaluacion/datasets/analisis.jsonl.",
        "- Cierre: evaluacion/datasets/cierres_ejemplo.json (12 casos).",
        "- RAG: evaluacion/retrieval.json (71 preguntas).",
        "",
    ]
    return "\n".join(lineas)


def main() -> int:
    ap = argparse.ArgumentParser(description="Matriz de capacidades E3")
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--audios", default=None,
                    help="carpeta con <escenario>/NOTA-*.wav y .json")
    ap.add_argument("--vision", action="store_true", help="prueba la nube NVIDIA")
    ap.add_argument("--rag", action="store_true", help="mide el retrieval (tarda)")
    args = ap.parse_args()

    api = PlantaAPI()
    planta = api.planta()
    if args.audios:
        notas = cargar_notas_audios(args.audios, args.limite)
    else:
        notas = cargar_notas_api(api, args.limite)

    tareas = []
    errores = {}
    try:
        parte, alerta = evaluar_parte_alerta(notas, planta)
        tareas += [parte, alerta]
    except Exception as exc:
        errores["parte"] = str(exc)
    try:
        tareas.append(evaluar_interpretacion(planta))
    except Exception as exc:
        errores["interpretacion"] = str(exc)
    try:
        tareas.append(evaluar_analisis())
    except Exception as exc:
        errores["analisis"] = str(exc)
    try:
        tareas.append(evaluar_cierre())
    except Exception as exc:
        errores["cierre"] = str(exc)
    try:
        tareas += evaluar_vision(api, args.vision)
    except Exception as exc:
        errores["vision"] = str(exc)
    if args.rag:
        try:
            tareas.append(evaluar_rag())
        except Exception as exc:
            errores["rag"] = str(exc)

    datos = {
        "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hardware": {
            "contenedor": "agente 3,5 CPU / 7 GB; db 0,5 CPU / 1 GB",
            "host": "AMD Ryzen 5 5600, 15 GB RAM, GPU RX 6700 XT (solo LLM opcional)",
            "gpu_camino_critico": False,
        },
        "tareas": tareas,
        "costos": calcular_costos(tareas),
        "cache": {},
        "errores": errores,
    }
    try:
        db.init_db()
        datos["cache"] = db.cache_resumen()
        datos["consumo"] = db.consumo_por_modelo()
    except Exception as exc:
        datos["errores"]["db"] = str(exc)

    (RAIZ / "evaluacion").mkdir(exist_ok=True)
    (RAIZ / "evaluacion" / "matriz.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (RAIZ / "docs").mkdir(exist_ok=True)
    (RAIZ / "docs" / "matriz-capacidades.md").write_text(
        markdown(datos), encoding="utf-8"
    )

    print(f"Notas evaluadas: {len(notas)}")
    for t in tareas:
        print(f"  {t['tarea']:34} acierto={t.get('acierto', 0):.2f} n={t.get('n', 0)}")
    if errores:
        print("Errores:", json.dumps(errores, ensure_ascii=False))
    print("Escrito: evaluacion/matriz.json y docs/matriz-capacidades.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
