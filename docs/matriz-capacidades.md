# Matriz de capacidades · Entrega 3

Generado: 2026-12-01T14:48:32+00:00 · contenedor del agente (3,5 CPU / 7 GB, sin GPU).

Cada tarea se midió con su dataset; el costo del camino crítico es USD 0
porque ASR, parser, alerta, reglas y cierre son locales.

## Router de modelos

| Tarea | Modelo | Ubicación | Fallback | Crítica |
|---|---|---|---|---|
| transcripcion | faster-whisper-small | planta | — | sí |
| extraccion | parser-determinista | planta | — | sí |
| interpretacion | tablet-determinista | planta | — | sí |
| alerta | reglas-s1-s4 | planta | — | sí |
| analisis | mbp4-historial | planta | — | sí |
| vision | nvidia/nemotron-3-nano-omni-30b-a3b-reasoning | nube | vision-local | no |
| cierre | parser-determinista | planta | — | sí |
| consulta | ministral-3:3b | host | plantilla | no |
| plantilla | plantilla-determinista | planta | — | sí |

## Resultados por tarea

| Tarea | Modelo | n | Acierto | Latencia | Memoria | Costo | Detalle |
|---|---|---:|---:|---:|---:|---:|---|
| transcripcion + extraccion | faster-whisper-small + parser-determinista | 59 | 0.73 | 2.642 s | 761 MB | USD 0.0000 | 80/109 campos |
| alerta de seguridad | reglas-s1-s4 | 1 | 1.00 | 0.000 s | 761 MB | USD 0.0000 | 1/1 inseguras detectadas |
| interpretacion de respuestas | tablet-determinista | 15 | 1.00 | 0.000 s | 761 MB | USD 0.0000 | 12/12 correcciones |
| analisis (causas + cita) | mbp4-historial | 10 | 1.00 | 0.000 s | 761 MB | USD 0.0000 | 10/10 fallas; 10/10 causas |
| cierre y certificacion | parser-determinista + CT-SVP-2025 | 12 | 1.00 | 0.001 s | 761 MB | USD 0.0000 | 12/12 estados; 12/12 montos |
| vision (fallback local) | heuristica-local | 1 | 1.00 | 0.000 s | 761 MB | USD 0.0000 | rotura de descarga detectada sin nube |
| vision (nube) | nvidia/nemotron-3-nano-omni-30b-a3b-reasoning | 1 | 1.00 | 4.882 s | — | USD 0.0000 | descarga, daño=True, confianza 0.95 |
| consulta RAG (retrieval) | e5-small + pgvector + full-text | 71 | 0.79 | — | — | USD 0.0000 | hit@5=0.789 recall@5=0.655 |

## Costos y presupuesto

| Concepto | Valor |
|---|---:|
| Costo por nota (camino crítico) | USD 0.0000 |
| Costo por orden (análisis + cierre) | USD 0.0000 |
| Presupuesto 1.000 notas | USD 0.00 |

Supuestos: camino_critico: local, USD 0 (ASR, parser, alerta, reglas); nube: solo vision y redactado opcional; mil_notas: 1000; escalados_con_foto: 0.1; costo_llamada_vision_usd: 0.0; nota: build.nvidia.com se uso con creditos; el costo es configurable con NVIDIA_COSTO_USD_LLAMADA

## Caching y reducción de contexto

- Las consultas RAG se cachean por hash de la pregunta normalizada: la
  segunda vez no se llama al LLM (0 tokens) y se mide en la tabla de cache
  de PostgreSQL.
- Al LLM se le pasan solo los 3 fragmentos mejor rankeados (-k 3) y
  LLM_MAX_TOKENS=200.
- El ASR, el parser y la detección no usan tokens.

## Degradación controlada

| Escenario | Camino crítico | Nube |
|---|---|---|
| Enlace caído | ASR, parser, alerta y cierre siguen en planta | la visión queda en cola; responde la heurística local |
| Sin NVIDIA_API_KEY | igual | heurística local + cola de fotos |
| Sin Ollama | igual | el RAG devuelve la evidencia citada sin redactar |

## Datasets

- Parte y alerta: notas de los escenarios (WAV grabados + verdad de campo).
- Interpretación: evaluacion/datasets/respuestas.jsonl.
- Análisis: evaluacion/datasets/analisis.jsonl.
- Cierre: evaluacion/datasets/cierres_ejemplo.json (12 casos).
- RAG: evaluacion/retrieval.json (71 preguntas).
