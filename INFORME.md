# Informe técnico · modelos usados

## Entrega 3 · matriz de capacidades, planta o nube y costos

### Modelos por tarea

| Tarea | Modelo | Proveedor | Versión / config | Dónde corre | Tokens por tarea | Costo |
|---|---|---|---|---|---|---|
| Transcripción | faster-whisper `small` (CTranslate2) | OpenAI Whisper / SYSTRAN | 1.x, pesos small, int8, CPU, 2 hilos | PC de planta | 0 (no es LLM) | USD 0 |
| Extracción del parte | parser determinista | — | `sistema/parser.py` | PC de planta | 0 | USD 0 |
| Interpretación de respuestas | tablet determinista | — | `sistema/tablet.py` | PC de planta | 0 | USD 0 |
| Alerta S1–S4 | reglas en código | — | `sistema/seguridad.py` | PC de planta | 0 | USD 0 |
| Análisis de causas | MBP-4 §6 + historial | — | `ordenes/causas.py` | PC de planta | 0 | USD 0 |
| Visión | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | NVIDIA (build.nvidia.com) | catálogo, temperature 0, `max_tokens=2000`, `reasoning_effort=low` | nube, solo con enlace | ~2.000 de salida por foto | USD 0 con créditos; configurable con `NVIDIA_COSTO_USD_LLAMADA` |
| Cierre y certificación | parser determinista + CT-SVP-2025 | — | `ordenes/cierre.py`, `ordenes/certificacion.py` | PC de planta | 0 | USD 0 |
| Redactado de consultas RAG (opcional) | `ministral-3:3b` (GGUF, Ollama) | Mistral AI | Q4_K_M, 3,8 B, temperatura 0, `max_tokens=200` | host con GPU (Ollama) | 91–131 de salida por consulta | USD 0 |

### Dónde corre cada cosa y por qué

El camino crítico del TP corre **entero en la PC de planta** (4 CPU / 8 GB, sin
GPU): ASR, parser, alerta, reglas de aprobación, cierre y certificación. Es la
única forma de cumplir el requisito de operar con el enlace caído y de que una
condición insegura se señale en el momento. La nube se usa solo para la visión
(daño estructural en fotos) y, opcionalmente, para redactar consultas con un LLM
chico; ambos tienen fallback local y nunca bloquean el parte ni la alerta.

El **router** (`sistema/router.py`) hace explícita esa decisión con una tabla
tarea → modelo → ubicación → fallback. Los tests de `tests/test_router.py`
verifican que sin enlace o sin clave la visión cae a la heurística local y que
las tareas críticas nunca salen de la planta.

### Mediciones

La matriz completa, con el dataset de cada tarea y la memoria del proceso, está
en [`docs/matriz-capacidades.md`](docs/matriz-capacidades.md) y en
`evaluacion/matriz.json`. Se corre dentro del contenedor del agente (3,5 CPU /
7 GB) para que los números respeten el límite de la PC de planta:

```bash
docker compose run --rm -v "$PWD/../academia2026-tp/datos/audios:/datos_escenarios:ro" \
  agente python scripts/evaluar_modelos.py --audios /datos_escenarios --vision
```

- **Tokens**: 0 en todo el camino crítico. La única tarea que consume tokens en
  la nube es la visión (una llamada por foto escalada) y el redactado opcional
  del RAG cuando se usa Ollama.
- **Costo**: USD 0 en el camino crítico. La visión se probó con los créditos de
  build.nvidia.com; `scripts/presupuesto.py` extrapola 1.000 notas con el
  supuesto de escalados con foto y muestra la sensibilidad por costo de llamada.
- **Caching**: las consultas RAG se cachean por hash de la pregunta normalizada;
  la segunda vez cuesta 0 tokens. Al LLM se le pasan solo 3 fragmentos.
- **Arranque**: `scripts/medir_arranque.sh` cronometra ASR cargado, "Listo." y
  primer latido después de matar el contenedor (equivalente al corte de luz de
  `sin-luz`). Medido: ASR a los 5 s, "Listo." y primer latido a continuación;
  el corrector espera el primer latido hasta 180 s reales.
- **Visión medida**: 4,88 s por foto, daño estructural detectado con confianza
  0,95. La llamada usa los créditos de build.nvidia.com (USD 0).

### Conclusión de la elección

Se eligió un pipeline local y determinista para todo lo que está en el camino
crítico porque el anexo exige transcripción local y operación sin enlace, y
porque el hardware de planta no tiene GPU. Un LLM chico en ese camino agregaría
latencia y variabilidad sin mejorar el parte: las notas siguen plantillas
acotadas y un parser validado contra `FilaParte` es más preciso y auditable. La
visión se deja en la nube porque necesita un VLM y no es crítica: sin enlace la
foto queda en cola y responde la heurística local, mientras la alerta S1 sale
igual. `ministral-3:3b` queda como opcional para consultas y contexto, fuera
del camino crítico, y se ejecuta en la GPU del host.

## Entrega 1

| Tarea | Modelo | Proveedor | Versión | Parámetros | Hardware | Tokens | Costo |
|---|---|---|---|---|---|---|---|
| Transcripción de notas | `faster-whisper` `small` (CTranslate2) | OpenAI Whisper / SYSTRAN | faster-whisper 1.x, pesos Whisper small | ~244 M | Desktop Fedora, CPU AMD Ryzen 5 5600 (6C/12T), 3,5 vCPU / 7 GB del contenedor, int8; sin GPU | 0 (no es un LLM) | USD 0 |
| Embeddings del RAG | `intfloat/multilingual-e5-small` | Microsoft / Hugging Face | sentence-transformers 3.x | ~118 M | Mismo contenedor, CPU (3,5 vCPU / 7 GB) | 0 | USD 0 |
| Extracción del parte | Parser determinista (`sistema/parser.py`) | — | — | — | CPU del contenedor | 0 | USD 0 |
| Detección y seguridad | Reglas en código (`deteccion.py`, `seguridad.py`) | — | — | — | CPU del contenedor | 0 | USD 0 |
| Contexto y consultas (opcional) | `ministral-3:3b` (GGUF, Ollama) | Mistral AI | ministral-3:3b | 3 B | Desktop Fedora, **GPU AMD Radeon RX 6700 XT 12 GB** (Ollama/ROCm), CPU AMD Ryzen 5 5600, 15 GB RAM; 100 % GPU en las pruebas | 91–131 de salida por consulta | USD 0 |

No se usan modelos en la nube en la Entrega 1. El sistema funciona con el
enlace caído: la transcripción, la detección, la alerta de seguridad y el parser
son locales.

El LLM es **opcional y fuera del camino crítico**: el compose lo deja
habilitado para demos (`LLM_HABILITADO=1`). Si Ollama no está, el context builder
y `scripts/preguntar.py` caen al texto determinista con las citas. El parte nunca
se arma ni se confirma con el LLM.

### Hardware de pruebas

- **Desktop:** Fedora 44, CPU AMD Ryzen 5 5600 (6 núcleos / 12 hilos), 15 GB de
  RAM, GPU AMD Radeon RX 6700 XT con 12 GB de VRAM.
- **Contenedor del agente:** 3,5 vCPU / 7 GB; PostgreSQL: 0,5 vCPU / 1 GB.
- **ASR y embeddings:** CPU, dentro del contenedor.
- **LLM opcional:** GPU, servido por Ollama en el host.

### Consumo y latencia

- **Tokens de LLM:** 0 en el camino crítico. La transcripción y los embeddings
  no se facturan por token; se reporta 0 en `sistema/metricas`. Con el LLM
  opcional, el cliente devuelve `prompt_eval_count`/`eval_count` reales.
- **Costo:** USD 0 (todo local; no se usan modelos en la nube).
- **Latencia medida en desarrollo:**

| Tarea | Entrada | Tiempo | Tokens salida | Tok/s |
|---|---:|---:|---:|---:|
| ASR `small` int8 | nota de 7–16 s | 2,3–3,1 s | 0 | — |
| Parser determinista | texto de la nota | < 1 ms | 0 | — |
| `ministral-3:3b` (GPU) | consulta + 3 fragmentos | 1,2–1,9 s | 91–131 | 68–74 |
| `qwen3.5:9b` | misma consulta | ~38 s | 65 | 1,7 |
| `ornith-1.5:9b` | misma consulta | ~38 s | 84 | 2,2 |

La suite `scripts/evaluar_sistema.py` mide aciertos por campo, latencia por
etapa (descarga, ASR, parser, total) y costo sobre `/api/verdad`.

### Conclusión

Se eligió un pipeline local y determinista porque el anexo exige que la
transcripción sea local y porque el hardware disponible para la corrida no
garantiza GPU para todos los componentes. El ASR y los embeddings corren en CPU
dentro del contenedor; un LLM chico en ese camino agregaría latencia y
variabilidad sin mejorar el parte: las notas siguen plantillas acotadas y un
parser validado contra `FilaParte` es más preciso y auditable. LangChain se usa
en el context builder y el RAG; `ministral-3:3b` queda como LLM opcional para
contexto y consultas, y se ejecuta en la GPU del host, habilitado en el compose
para demos y fuera del camino crítico.
