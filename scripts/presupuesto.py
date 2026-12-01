"""Presupuesto de costos para 1.000 notas (E3 · 4.4).

Lee la matriz medida y los contadores reales de PostgreSQL (cache y pasos) y
calcula el costo por nota, por orden y el presupuesto para 1.000 notas.

    docker compose run --rm agente python scripts/presupuesto.py
    docker compose run --rm agente python scripts/presupuesto.py --vision-usd 0.005
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sistema import db

RAIZ = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser(description="Costo por nota/orden y presupuesto")
    ap.add_argument("--vision-usd", type=float, default=None,
                    help="costo estimado por llamada de visión (USD)")
    ap.add_argument("--escalados", type=float, default=0.10,
                    help="fracción de notas escaladas con foto (default 0,10)")
    ap.add_argument("--notas", type=int, default=1000)
    args = ap.parse_args()

    matriz = json.loads((RAIZ / "evaluacion" / "matriz.json").read_text(encoding="utf-8"))
    costo_vision = args.vision_usd
    if costo_vision is None:
        costo_vision = float(
            matriz["costos"]["supuestos"].get("costo_llamada_vision_usd", 0)
        )

    por_nota = 0.0
    por_orden = costo_vision
    total = args.notas * por_nota + args.notas * args.escalados * por_orden

    print("Presupuesto de costos · E3")
    print("=" * 46)
    print(f"Notas consideradas:      {args.notas}")
    print(f"Escalados con foto:      {args.escalados:.0%}")
    print(f"Costo por nota:          USD {por_nota:.4f} (camino crítico local)")
    print(f"Costo por orden:         USD {por_orden:.4f} (visión)")
    print(f"Presupuesto {args.notas:>4} notas:   USD {total:.2f}")
    print()
    print("Sensibilidad (visión USD/llamada -> presupuesto):")
    for c in (0.0, 0.001, 0.005, 0.01, 0.05):
        print(f"  USD {c:0.3f} -> USD {args.notas * args.escalados * c:,.2f}")

    try:
        db.init_db()
        cache = db.cache_resumen()
        print()
        print(f"Caché de consultas: {cache['entradas']} entradas, "
              f"{cache['usos']} usos (una consulta repetida cuesta 0 tokens).")
        print()
        print("Pasos registrados por tarea:")
        for fila in db.pasos_resumen():
            print(
                f"  {fila['tarea']:20} llamadas={fila['llamadas']:>4} "
                f"tokens={fila['tokens_entrada'] + fila['tokens_salida']:>6} "
                f"costo=USD {fila['costo_usd'] or 0:.4f} "
                f"latencia={fila['latencia_media_s'] or 0:.3f} s"
            )
    except Exception as exc:
        print(f"\nNo se pudo leer PostgreSQL: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
