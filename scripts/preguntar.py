"""Pregunta al corpus indexado y redacta la respuesta con el LLM local.

    docker compose run --rm agente python scripts/preguntar.py \
        "¿Cuál es el límite de vibración de la bomba B-101?"

Recupera fragmentos con la búsqueda híbrida (pgvector + full-text) y deja que
Ollama redacte con citas. Si el LLM no está disponible, imprime la evidencia
recuperada: el script nunca falla por culpa del modelo.

Con --repetir N corre la misma pregunta N veces para medir el caché: a partir
de la segunda, la respuesta sale de PostgreSQL sin llamar al LLM (0 tokens).
"""

from __future__ import annotations

import argparse
import sys
import time

from sistema import db, registro, router
from sistema.config import settings
from sistema.contexto import responder_consulta
from sistema.llm import LLM
from sistema.rag.buscar import RAG
from sistema.rag.cache import clave_cache
from sistema.rag.indexar import asegurar_indice


def _una(pregunta: str, rag: RAG, k: int, usar_cache: bool) -> tuple[dict, bool, float]:
    recuperados = rag.buscar(pregunta, k=k, min_score=settings.rag_min_score)
    if not recuperados:
        return (
            {"texto": "No encontré evidencia suficiente en el corpus para responder.",
             "citas": [], "citas_recuperadas": [], "generado_por": "sin_evidencia",
             "suficiente": False, "fallback": "sin_evidencia"},
            False,
            0.0,
        )
    clave = clave_cache(pregunta)
    if usar_cache:
        cacheada = db.cache_obtener(clave)
        if cacheada is not None:
            # Un hit no consume tokens: se informa 0 y no se registra consumo.
            cacheada = dict(cacheada)
            cacheada["tokens_entrada"] = 0
            cacheada["tokens_salida"] = 0
            return cacheada, True, 0.0
    inicio = time.perf_counter()
    salida = responder_consulta(pregunta, recuperados)
    segundos = time.perf_counter() - inicio
    if salida.get("suficiente") is True:
        try:
            db.cache_guardar(clave, pregunta, salida)
        except Exception as exc:
            print(f"No se pudo guardar el caché: {exc}", file=sys.stderr)
    return salida, False, segundos


def main() -> int:
    ap = argparse.ArgumentParser(description="Consulta al RAG con LLM local opcional")
    ap.add_argument("pregunta", nargs="+", help="Pregunta en lenguaje natural")
    # Menos fragmentos = menos ruido para un modelo chico. El retrieval sigue
    # siendo híbrido; solo se le pasa al LLM lo mejor rankeado.
    ap.add_argument("-k", type=int, default=3, help="Fragmentos a usar (default 3)")
    ap.add_argument("--repetir", type=int, default=1, help="repite la consulta para medir caché")
    ap.add_argument("--sin-cache", action="store_true", help="no usa el caché de consultas")
    args = ap.parse_args()
    pregunta = " ".join(args.pregunta)

    db.init_db()
    rag = RAG()
    if db.rag_count() == 0:
        print("Índice vacío: indexando el corpus desde la planta...")
        asegurar_indice(rag)

    salida = None
    hits = 0
    for i in range(max(1, args.repetir)):
        ruta = router.elegir("consulta", disponibles={router.ruta("consulta").modelo: LLM().disponible()})
        with registro.medir_paso(
            "consulta",
            modelo=ruta.modelo,
            ubicacion=ruta.ubicacion,
            tool="rag.responder_consulta",
            argumentos={"pregunta": pregunta[:200], "k": args.k,
                        "intento": i + 1, "cache": not args.sin_cache},
        ) as paso:
            salida, desde_cache, segundos = _una(
                pregunta, rag, args.k, usar_cache=not args.sin_cache
            )
            # Un cache-hit no consume tokens: se registra 0 en el paso.
            paso["tokens_entrada"] = 0 if desde_cache else int(salida.get("tokens_entrada") or 0)
            paso["tokens_salida"] = 0 if desde_cache else int(salida.get("tokens_salida") or 0)
            paso["resultado"] = (
                ("cache-hit" if desde_cache else f"llm={salida.get('generado_por')}")
                + (f" fallback={salida['fallback']}" if salida.get("fallback") else "")
            )
        if desde_cache:
            hits += 1
        if args.repetir > 1:
            print(
                f"  intento {i + 1}: "
                f"{salida.get('generado_por')} en {segundos:.3f} s"
                + (" (cache)" if desde_cache else ""),
                file=sys.stderr,
            )
        if salida.get("tokens_salida") and not desde_cache:
            try:
                db.registrar_consumo(
                    salida["generado_por"],
                    salida.get("tokens_entrada", 0),
                    salida["tokens_salida"],
                    salida["tokens_salida"] / segundos if segundos else None,
                )
            except Exception as exc:
                print(f"No se pudo registrar el consumo: {exc}", file=sys.stderr)

    print(salida["texto"])
    print()
    print("Citas usadas:", ", ".join(salida["citas"]) or "(sin citas)")
    print(
        "Fuentes recuperadas:",
        ", ".join(salida.get("citas_recuperadas", [])) or "(sin fuentes)",
    )
    print(f"Generado por: {salida['generado_por']}")
    if salida.get("fallback"):
        print(f"Fallback: {salida['fallback']}", file=sys.stderr)
    if salida.get("tokens_salida"):
        print(
            f"Tokens: entrada={salida.get('tokens_entrada', 0)} "
            f"salida={salida['tokens_salida']}"
        )
    if args.repetir > 1:
        print(f"Cache: {hits}/{args.repetir} respuestas desde PostgreSQL")
    if salida.get("fallback") == "sin_llm":
        print(
            "Nota: el LLM no está disponible; se muestra la evidencia sin redactar.",
            file=sys.stderr,
        )
    elif salida.get("fallback"):
        print(
            f"Guardia: respuesta rechazada ({salida['fallback']}); "
            "se muestra la evidencia.",
            file=sys.stderr,
        )
    try:
        db.registrar_consulta(pregunta, rag.buscar(pregunta, k=args.k,
                            min_score=settings.rag_min_score), salida)
    except Exception as exc:
        print(f"No se pudo auditar la consulta: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
