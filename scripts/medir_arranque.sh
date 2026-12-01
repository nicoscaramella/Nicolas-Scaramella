#!/usr/bin/env bash
# Mide el arranque después de un corte de luz (E3 · 4.3).
#
# El corte de luz de sin-luz mata los contenedores con label academia.planta=pc.
# Este script hace lo mismo sobre el agente, lo vuelve a levantar y cronometra
# hasta: ASR cargado, "Listo." y primer latido. El corrector espera el primer
# latido hasta 180 s reales, así que este número tiene que quedar muy debajo.
#
#   ./scripts/medir_arranque.sh
set -euo pipefail
cd "$(dirname "$0")/.."

SERVICIO="${1:-agente}"
desde=$(date +%s)
echo "Cortando $SERVICIO (simula el corte de luz)..."
docker compose kill "$SERVICIO" >/dev/null
docker compose up -d "$SERVICIO" >/dev/null

esperar() {
  local patron="$1" limite="$2" inicio
  inicio=$(date +%s)
  while true; do
    if docker compose logs --since "$desde" "$SERVICIO" 2>/dev/null | grep -q "$patron"; then
      echo $(( $(date +%s) - inicio ))
      return 0
    fi
    if [ $(( $(date +%s) - inicio )) -ge "$limite" ]; then
      echo "timeout"
      return 1
    fi
    sleep 1
  done
}

asr=$(esperar "ASR .* cargado" 180 || true)
listo=$(esperar "Listo\." 180 || true)
latido=$(esperar "Latido enlace_ok=" 90 || true)
ordenes=$(docker compose logs --since "$desde" "$SERVICIO" 2>/dev/null | grep -c "Órdenes abiertas recuperadas" || true)

echo
echo "Arranque de $SERVICIO después del corte:"
echo "  ASR cargado:            ${asr} s"
echo "  Listo (escuchando):     ${listo} s"
echo "  Primer latido:          ${latido} s"
echo "  Órdenes recuperadas:    ${ordenes} vez/veces en el log"
echo
echo "Referencia del corrector: espera el primer latido hasta 180 s reales."
