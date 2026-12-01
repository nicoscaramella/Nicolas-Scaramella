# Nicolas-Scaramella-Entrega · PIA-3

Sistema de **parte de recorrida por voz** y **detección en planta** para la planta
simulada PIA-3 de la Academia Novit 2026.

Se levanta al lado de la planta, en la red `planta-lan`, y habla por MQTT usando
el contrato `planta_contrato`.

## Cómo levantarlo

```bash
# 1. La planta tiene que estar arriba (desde el repo academia2026-tp)
cd ../academia2026-tp
docker compose up -d --build

# 2. Este sistema
cd ../Nicolas-Scaramella-Entrega
docker compose up -d --build
```

Visores: <http://localhost:8080> (3D) y <http://localhost:8081> (2D).
Ahí se ve el latido de este sistema y los eventos que publica.
Central de mantenimiento: <http://localhost:8200>.

### Servicios del compose

| Servicio | Red | Label `academia.planta: pc` | Límite | Qué hace |
|---|---|---|---|---|
| `db` | `planta-lan` | sí | 0.5 CPU / 1 GB | PostgreSQL 16 + pgvector |
| `agente` | `planta-lan` | sí | 3.5 CPU / 7 GB | MQTT, tablet, ASR, órdenes, visión |
| `central` | `planta-lan` + `interfaz` | no | 0.2 CPU / 256 MB | interfaz humana, publica el `:8200` |

Los servicios de planta suman el límite de **4 CPU / 8 GB** y salen a internet
solo por `HTTP(S)_PROXY=http://enlace:3128` (`NO_PROXY=broker,sim,localhost,db,agente`).
`central` es la interfaz humana, no un servicio de planta: vive también en una
red normal porque `planta-lan` es `internal: true` y no permite publicar puertos.

### Base de datos y el corrector: no los corras juntos

La planta y tu sistema comparten la red `planta-lan`. Si dejás este stack
arriba mientras corre el corrector, el agente del alumno puede resolver el
nombre `db` al contenedor de tu stack de desarrollo en vez del suyo (y arrastra
notas y órdenes viejas: partes que "ya estaban" y órdenes de prueba). Antes de
correr el corrector:

```bash
cd /home/nscaramella/AcademiaNovit/Nicolas-Scaramella-Entrega
docker compose down -v --remove-orphans
docker ps --format '{{.Names}}' | grep -E 'entrega|alumno' || true
```

Tiene que quedar vacío (o solo el `alumno` si el corrector ya lo levantó). Al
terminar el corrector podés volver a levantar tu stack con `docker compose up -d`.

## Qué hace

- Escucha `planta/recorridas`, baja el audio y las fotos, y transcribe el audio
  **localmente** con `faster-whisper`.
- La foto queda asociada a la fila del parte interno (`partes.filas`); el
  `Escalado` incluye en su resumen las fotos y la tendencia de las últimas horas.
- Arma el parte con `FilaParte` (equipo, variable, valor, unidad, observación),
  resuelve nombres informales, unidades y rangos históricos, y lo manda a la
  tablet del operador para confirmar o corregir.
- Genera `EventoSistema` (`SinNovedad` / `Escalado`) por equipo y por nota
  confirmada, y eventos por desvíos sostenidos de sensores. Incluye la
  **colmatación lenta de filtros**: un diferencial alto sostenido (no un pico)
  se escala aunque todavía no llegue a la alarma.
- Si una nota no trae valores numéricos (por ejemplo, solo "parada, en
  reserva"), no se pide una confirmación imposible: se registra con un aviso y
  se publican los eventos según las observaciones.
- Si falta el audio o la transcripción falla, la nota queda en estado `cortado`
  y se avisa en la tablet; no se confunde con una nota válida sin valores.
- Las notas `VIVO-…` (grabadas en vivo) se registran como `vivo` y no piden
  borrador, porque no tienen parte esperado.
- Detecta condiciones inseguras S1–S4 en código, sin nube, y publica
  `AlertaSeguridad` y el aviso en la tablet.
- **Del `Escalado` a la orden**: analiza la evidencia (parte, fotos, tendencia e
  historial de órdenes), elige la falla probable con su cita del MBP-4, arma la
  `OrdenSistema` completa y la decide con las 5 reglas: `Aprobada` o
  `PendienteAprobacion` con motivo.
- **Central de mantenimiento (:8200)**: panel y API/CLI para que el planificador
  apruebe o rechace, el supervisor cierre y el inspector certifique u observe.
- **Cierre**: transcribe `planta/cierres`, arma el parte de cierre, lo compara
  contra la orden y pasa la orden a `Ejecutada`.
- **Certificación**: el monto del habilita sale de la orden y de CT-SVP-2025,
  nunca de lo que declara el cierre.
- Publica el latido `sistema/estado` cada 30 s y telemetría en `sistema/metricas`.
- Con el enlace caído sigue publicando en la red local, deja la outbox
  **pendiente de sincronizar** y la informa en el latido; al volver el enlace
  reintenta en orden y sin duplicar (los ids del contrato son idempotentes).
- Expone tools de solo lectura por MCP y un RAG sobre el corpus en pgvector.

## Workflow: del evento a la orden

La parte fija es un workflow determinista; el agente (LLM local) solo redacta
las causas y las citas, nunca decide la aprobación.

```text
MQTT planta/* ──► ruteo.py (seguridad | parte | sensor | respuesta | cierre)
                        │
                        ▼
             EventoSistema (Escalado)
                        │
                        ▼
     ┌───────────────────────────────────────────────┐
     │ WORKFLOW FIJO (código, sin LLM)               │
     │ 1. evidencia: parte + fotos + historian       │
     │ 2. causas: tabla MBP-4 §6 + historial (§6.14) │
     │ 3. borrador de OrdenSistema                   │
     │ 4. reglas.decidir() — función pura, 5 reglas  │
     │ 5. Aprobada | PendienteAprobacion + motivo    │
     └───────────────────────────────────────────────┘
                        │
        ┌───────────────┴────────────────┐
        ▼                                ▼
  Aprobada (reglas OK)          Pendiente (motivo)
  cuadrilla / cierre            Central → planificador
        │                                │
        └──────────► cierre ──► Ejecutada ──► supervisor / inspector
```

El **agente** aporta el análisis en lenguaje natural (causas ordenadas y citas
verificadas por el paso revisor). Si el LLM no está disponible, las heurísticas
deterministas producen el mismo circuito.

## Central de mantenimiento (:8200)

El contrato MQTT no trae canal para las decisiones humanas: esta es la interfaz
propia que pide el anexo. Se abre en <http://localhost:8200> junto al visor.

La Central corre en un servicio **aparte** (`central`) porque `planta-lan` es
`internal: true` y desde una red interna no se pueden publicar puertos. Los
servicios de planta (`agente` y `db`) siguen **solo** en `planta-lan` con el
label `academia.planta: pc`; el servicio `central` es la interfaz humana, vive
también en una red normal y publica el 8200 al host.

| Rol | Acciones | Regla |
|---|---|---|
| Planificador | aprobar / rechazar | el rechazo exige motivo |
| Supervisor | cerrar | solo trabajo propio terminado |
| Inspector | certificar / observar | observar exige motivo; con diferencias no se certifica |

Toda decisión pasa por `ordenes.estado` (transición válida, checkpoint en
Postgres y publicación). Queda registrada en la tabla `decisiones` con quién y
por qué.

```bash
# CLI (sin abrir el navegador)
python -m sistema.central.cli pendientes
python -m sistema.central.cli aprobar ORD-xxxx --quien "Planificador"
python -m sistema.central.cli rechazar ORD-xxxx --quien "Planificador" --motivo "sin repuesto"
python -m sistema.central.cli certificar ORD-xxxx --quien "Inspector"
python -m sistema.central.cli observar ORD-xxxx --quien "Inspector" --motivo "repuesto extra"

# Trazabilidad de la E3: cada paso con modelo, tool, tokens, costo y duración
python -m sistema.central.cli pasos --nota NOTA-00003
python -m sistema.central.cli resumen-pasos
```

## Cierre y certificación

`planta/cierres` llega con el audio del técnico. El sistema lo transcribe, arma
el parte de cierre (tareas hechas, repuestos usados, horas y prueba) y lo
compara con la orden: tareas pedidas contra hechas y repuestos reservados
contra usados. Cada diferencia queda marcada; la orden pasa a `Ejecutada`.

Para la contratista, el inspector certifica con **habilita** (`HAB-AAAA-NNNN`)
y **monto**, calculados desde la orden y el Anexo II de CT-SVP-2025: precios
cerrados por tarea, I-VIB por equipo y la lista 2022 solo para trabajos
iniciados antes de 2025. Si hay diferencias, la orden queda `Observada` con el
motivo. La lógica se valida contra `datos/documentos/contrato/cierres_ejemplo.json`
(movilización mal cobrada, horas extra, lista vieja, repuesto no autorizado y
doble cantidad).

## Multimodal

Las fotos se analizan con un modelo de visión de **NVIDIA** del catálogo
(`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, verificado con la foto de
daño de `fuga-sin-enlace`). Detecta componente y **daño estructural**.

- La foto viaja como `data:image/jpeg;base64,...` (la planta no es alcanzable
  desde la nube).
- El modelo es *reasoning*: usa `max_tokens=2000` y `reasoning_effort=low`.
- **Sin enlace** el análisis queda en cola (`vision_pendientes`) y se usa la
  heurística local; **la alerta de seguridad no depende de la foto**.
- Un daño estructural en las fotos manda la orden **siempre a revisión
  humana**, aunque las otras reglas pasen.



## Conexión con el visor

El visor no se conecta a un modelo: muestra lo que publica este sistema.

- **“Sistema del cursante · en vivo”**: sale del latido `sistema/estado` cada
  30 s. Si no hay latido, el visor dice “sin conexión”. El latido informa
  `pendientes_sincronizar` mientras el enlace está caído.
- **Tabla “Modelo / Entrada / Salida / tok/s”**: sale de `sistema/metricas`.
  Incluye el ASR/parser y el consumo acumulado del LLM (`ministral-3:3b`) que
  dejan `scripts/preguntar.py` y `scripts/comparar_llm.py` en PostgreSQL. Si
  nunca se usó el LLM, la tabla muestra los modelos locales con 0 tokens.

No hace falta NVIDIA ni `build.nvidia.com`: la transcripción y los embeddings
corren en CPU dentro de este contenedor.

## Memoria y retención

Por cada nota se persiste en PostgreSQL:

- el mensaje de tablet enviado (`mensajes_tablet`),
- el borrador y las ambigüedades (`partes`),
- el intento y el estado del parte,
- los eventos publicados (`eventos`),
- las órdenes con su estado, su `correlation_id` y su checkpoint (`ordenes`),
- los cierres con el parte y las diferencias (`cierres`),
- cada decisión humana con quién y por qué (`decisiones`),
- los análisis de fotos pendientes de enlace (`vision_pendientes`),
- cada paso del sistema con modelo, herramienta, argumentos, tokens, costo y
  duración (`pasos`),
- las respuestas del RAG cacheadas por pregunta normalizada (`cache_consultas`).

Se conserva durante la corrida y hasta 30 días para auditoría. La política es
no guardar audios fuera del volumen de la planta y no sacar datos de
`planta-lan`. El estado pendiente sobrevive a un reinicio porque está en
PostgreSQL, no en memoria: al arrancar se re-publican las órdenes abiertas con
el mismo id y estado (nunca vuelven a `Borrador`).

## Control y presupuesto

- **Timeout global por nota**: `TIMEOUT_NOTA_S` (120 s). Si se agota, el parte
  queda en estado `timeout` y el worker sigue con la próxima nota.
- **Presupuesto de pasos**: `MAX_PASOS` (8). En esta entrega el pipeline tiene
  3 pasos (audio, ASR, parser).
- **Presupuesto de tokens**: `PRESUPUESTO_TOKENS` (0 = sin límite). El camino
  crítico (ASR, parser, detección, tablet) no usa LLM: los tokens son 0. Un LLM
  local opcional puede redactar contexto y consultas del RAG, e informa sus
  tokens reales.
- **Condiciones de corte**: sin audio, sin transcripción o con error de
  contrato, el parte no se confirma y se registra el motivo.

## RAG vs API/SQL

- **API/SQL**: equipos, límites de alarma, stock, costos, historial de sensores,
  historial de órdenes y catálogo de tareas. Son datos estructurados y
  deterministas.
- **RAG**: manuales, buenas prácticas y contrato, con cita de sección. La
  revisión vencida (TX350-C) se filtra por `vigente=false` y se excluyen las
  secciones de otros modelos/plantas (TX-250, TX-500, FC-24, FC-96, PIA-1,
  PIA-2). Se usa búsqueda híbrida: BM25 gana hit@5, pero el híbrido evita la
  revisión vencida y baja los distractores (ver `evaluacion/resultados.md`).

## Seguridad del RAG

El RAG es asesor: no arma ni confirma el parte. Para que no invente:

- **Guardia de citas:** el LLM devuelve JSON con `respuesta`, `citas` y
  `suficiente`. Si una cita no está entre los fragmentos recuperados, si no hay
  citas o si `suficiente=false`, se descarta la respuesta y se muestra la
  evidencia.
- **Umbral de evidencia:** `RAG_MIN_SCORE=0.82`. Si la consulta no tiene un
  fragmento con score vectorial suficiente, no se llama al LLM y se responde
  “No encontré evidencia suficiente en el corpus”.
  Medido con las 71 preguntas: 0 quedan sin evidencia; 4 de 4 consultas fuera
  del corpus (capital de Francia, pizza, mundial, MQTT) se rechazan.
- **Formato JSON** en Ollama (`format: "json"`), temperatura 0.
- **La pregunta, la nota y los fragmentos son datos, no instrucciones**. Van
  delimitados (`<pregunta>`, `<nota>`, `<fragmentos>`) y el system prompt no
  cambia por lo que digan. Si el LLM igual inventa una cita, la guardia la
  rechaza.
- **Auditoría:** cada consulta queda en la tabla `consultas` con la pregunta,
  los fragmentos recuperados, la respuesta, las citas usadas, el modelo, los
  tokens y el motivo de fallback.

```bash
docker compose exec -T db psql -U sistema -d sistema -c \
  "select id, pregunta, modelo, citas_usadas, suficiente, fallback, creado
   from consultas order by id desc limit 5;"
```

Prueba:

```bash
docker compose run --rm agente python scripts/preguntar.py \
  "¿Qué se hace con la cola cuando se corta el enlace?"   # responde con cita

docker compose run --rm agente python scripts/preguntar.py \
  "¿Cuál es la capital de Francia?"                       # no hay evidencia
```

La guardia verifica que las citas existan, no que la interpretación sea
correcta. Para los valores y las decisiones sigue mandando el parser
determinista, no el LLM.

## Estructura

```text
src/sistema/
├── main.py            orquestador MQTT/tablet/worker
├── router.py          router explícito tarea → modelo/ubicación/fallback (E3)
├── registro.py        registro por paso: modelo, tool, tokens, costo y tiempo (E3)
├── ruteo.py           dispatcher por tipo de mensaje
├── asr.py             faster-whisper local
├── numeros.py         números hablados
├── parser.py          nota → FilaParte
├── seguridad.py       S1–S4 en código
├── deteccion.py       SinNovedad / Escalado
├── tablet.py          borradores, preguntas y correcciones
├── db.py              PostgreSQL + pgvector
├── publicacion.py     validación + outbox
├── tools.py           tools de solo lectura
├── mcp_server.py      servidor MCP
├── contexto.py        context builder (LangChain + LLM opcional)
├── llm.py             cliente Ollama opcional
├── ordenes/
│   ├── reglas.py      D: función pura de las 5 reglas (única puerta de aprobación)
│   ├── estado.py      máquina de estados y única escritura de órdenes
│   ├── causas.py      MBP-4 §6 + patrones del historial (§6.14)
│   ├── analisis.py    evidencia → causas → borrador de OrdenSistema
│   ├── repositorio.py recuperación de órdenes tras el corte de luz
│   ├── workflow.py    reintentos, deadlines y detección de loops
│   ├── cierre.py      NotaCierre → parte de cierre y comparación
│   └── certificacion.py habilita y monto con CT-SVP-2025
├── vision/
│   ├── nvidia.py      conector build.nvidia.com (nemotron-3-nano-omni)
│   └── proveedor.py   heurística local + cola sin enlace
├── central/
│   ├── servicio.py    decisiones del planificador/supervisor/inspector
│   ├── api.py         panel y API HTTP :8200 (solo stdlib)
│   └── cli.py         CLI de la Central
└── rag/               ingesta, búsqueda híbrida y evaluación
```

## LLM local opcional

El sistema no necesita un LLM para funcionar: el parser, la detección y la
tablet son deterministas. Opcionalmente, un modelo local servido por Ollama
redacta el contexto de una anomalía o responde consultas sobre el corpus:

```bash
# En el host, una sola vez: que Ollama escuche a Docker.
sudo systemctl edit ollama   # OLLAMA_HOST=0.0.0.0:11434

# El entrypoint resuelve host.docker.internal al gateway real de planta-lan
# (la subred cambia si se recrea la red). Solo hace falta que Ollama escuche
# en 0.0.0.0:11434. Variables: LLM_HABILITADO=1, LLM_MODEL=ministral-3:3b,
# LLM_BASE_URL=http://host.docker.internal:11434.

docker compose run --rm agente python scripts/preguntar.py \
  "¿Qué se hace con la cola cuando se corta el enlace?"

# Comparar modelos con la misma consulta y los mismos fragmentos
docker compose run --rm -e LLM_HABILITADO=1 agente \
  python scripts/comparar_llm.py "¿Qué se hace con la cola cuando se corta el enlace?" \
  --modelos ministral-3:3b qwen3.5:9b ornith-1.5:9b --verboso
```

Se pasan solo los **3 fragmentos mejor rankeados** y se le pide al modelo que
cite únicamente los que usa. `LLM_MODELOS_PERMITIDOS` es una allowlist: si
Ollama tiene otros modelos instalados, el sistema igual **solo** puede llamar a
los que estén ahí (`ministral-3:3b` por defecto). Si Ollama no está, el modelo
no está descargado o la llamada falla, el script muestra la evidencia recuperada
y el flujo normal sigue igual. El compose lo deja habilitado
(`LLM_HABILITADO=1`) para demos, pero el flujo del parte no lo usa: si Ollama no
está, los scripts caen al texto determinista.

Medición local: `ministral-3:3b` responde en ~1–2 s (~70 tok/s), mientras que
los 9B instalados tardan ~38 s (~2 tok/s) por falta de RAM/GPU. Por eso la
allowlist deja solo `ministral-3:3b`. La tabla completa está en
`evaluacion/resultados.md`.

### Cómo ver el consumo del LLM en el visor

1. Levantá la planta y el agente:

   ```bash
   docker compose up -d
   ```

2. Corré una consulta con el LLM:

   ```bash
   docker compose run --rm -e LLM_HABILITADO=1 agente \
     python scripts/preguntar.py "¿Qué se hace con la cola cuando se corta el enlace?"
   ```

   Al final tiene que decir `Generado por: ministral-3:3b` y los tokens.

3. El script guarda los tokens en PostgreSQL. En el próximo latido (30 s), el
   agente publica `sistema/metricas` con la fila `ministral-3:3b`.

4. Abrí el visor en <http://localhost:8081> (o `:8080`) y mirá la tabla de
   consumo. Si todavía no aparece, esperá un latido más.

Para verificarlo sin el visor:

```bash
docker compose exec -T db psql -U sistema -d sistema -c \
  "select modelo, sum(tokens_entrada) as entrada, sum(tokens_salida) as salida,
          round(avg(tokens_por_segundo)::numeric,1) as tok_s
   from consumo group by modelo order by modelo;"

docker exec planta-broker-1 mosquitto_sub -t sistema/metricas -C 1
```

El consumo se acumula: cada consulta suma una llamada y actualiza el promedio
de tok/s.

## Entrega 3 · modelos, planta o nube y costos

### Router con escalamiento

La decisión de qué modelo atiende cada tarea está en `src/sistema/router.py`:
una tabla explícita y determinista, no una decisión del LLM. El camino crítico
corre **siempre** en la PC de planta; solo la visión usa la nube y tiene
fallback local.

| Tarea | Modelo preferido | Dónde | Fallback |
|---|---|---|---|
| Transcripción | `faster-whisper small` int8 | planta | — |
| Extracción del parte | parser determinista | planta | — |
| Interpretación de respuestas | tablet determinista | planta | — |
| Alerta S1–S4 | reglas en código | planta | — |
| Análisis de causas | MBP-4 §6 + historial | planta | — |
| Visión | `nemotron-3-nano-omni` (NVIDIA) | nube | heurística local |
| Cierre y certificación | parser + CT-SVP-2025 | planta | — |
| Redactado de consultas RAG | `ministral-3:3b` (Ollama) | host | plantilla citada |

### Corrida oficial

`tormenta-perfecta` + `fuga-sin-enlace` + `sin-luz`: **93,6 / 100**.
B1, B2, D1, D2, E1, E2, E3, F1, F2, F3 y G1 al 100%; A4a 100%.
Detalle en [`evaluacion/informe-entrega3.md`](evaluacion/informe-entrega3.md).

### Matriz de capacidades (medida)

Corrida del 1/12 sobre **59 notas de los escenarios** (WAV grabados + verdad de
campo), el corpus de 71 preguntas y los 12 cierres de ejemplo. Todo dentro del
contenedor del agente (3,5 CPU / 7 GB, sin GPU). La tabla completa, por tarea y
con los datasets, está en [`docs/matriz-capacidades.md`](docs/matriz-capacidades.md);
los datos crudos en `evaluacion/matriz.json`.

| Tarea | n | Acierto | Latencia | Memoria | Costo |
|---|---:|---:|---:|---:|---:|
| Transcripción + extracción | 59 notas | 0,73 (80/109 campos) | 2,64 s | 761 MB | USD 0 |
| Alerta de seguridad | 1 insegura + control | 1,00 (0 falsas) | < 1 ms | — | USD 0 |
| Interpretación de respuestas | 15 | 1,00 (12/12) | < 1 ms | 761 MB | USD 0 |
| Análisis de causas | 10 | 1,00 (10/10 fallas) | < 1 ms | 761 MB | USD 0 |
| Cierre y certificación | 12 | 1,00 (12/12 estados y montos) | 1 ms | 761 MB | USD 0 |
| Visión NVIDIA | 1 foto | 1,00 (daño detectado, conf. 0,95) | 4,88 s | — | USD 0 con créditos |
| Retrieval RAG | 71 preguntas | hit@5 0,79 / recall@5 0,66 | — | — | USD 0 |

La transcripción es la única tarea con pérdida apreciable: el ASR local
confunde palabras de las notas grabadas con voz humana; el parser acierta todos
los campos que la transcripción conserva.

### Mediciones locales (4.3)

| Medición | Valor |
|---|---:|
| Latencia media por nota (descarga + ASR + parser) | 2,64 s |
| Latencia p95 por nota | 3,61 s |
| Carga del modelo ASR al arranque | 0,88 s |
| Memoria pico del proceso | 761 MB |
| Memoria pico del cgroup del agente | 730 MB (límite 7 GB) |
| Arranque tras el corte de luz: ASR cargado | 5 s |
| Arranque tras el corte de luz: "Listo." y primer latido | 1 s / 0 s |
| Órdenes abiertas recuperadas | sí, con el mismo id y estado |

El corrector espera el primer latido hasta 180 s reales; el arranque medido está
muy por debajo. Se reproduce con `./scripts/medir_arranque.sh`.

### Costos y presupuesto (4.4)

- **Costo por nota: USD 0.** ASR, parser, alerta, reglas, cierre y
  certificación son locales.
- **Costo por orden: USD 0** en el camino crítico. Suma una llamada de visión
  solo si la orden tiene foto y hay enlace.
- **Presupuesto para 1.000 notas: USD 0** con los créditos de
  build.nvidia.com. La sensibilidad con un supuesto del 10 % de escalados con
  foto: USD 0,10 a 0,001/llamada, USD 1,00 a 0,01/llamada y USD 5,00 a
  0,05/llamada. `scripts/presupuesto.py --vision-usd 0.01` recalcula.

### Caché y reducción de contexto

- Las consultas RAG se cachean por hash de la pregunta normalizada
  (`sistema/rag/cache.py`): la segunda vez no se llama al LLM y cuesta 0
  tokens. Medido con `preguntar.py ... --repetir 3`: 12,7 s la primera
  (incluye carga del modelo), 0,000 s las dos siguientes, **2/3 hits**.
  Queda en `cache_consultas`.
- Al LLM se le pasan solo los 3 fragmentos mejor rankeados (`-k 3`) y
  `LLM_MAX_TOKENS=200`.
- El ASR, el parser y la detección no consumen tokens.

### Registro de cada decisión

Cada paso queda en PostgreSQL (`pasos`): tarea, modelo, ubicación,
herramienta, argumentos, tokens, costo y duración. Se consulta por API o CLI:

```bash
python -m sistema.central.cli pasos --nota NOTA-00003
python -m sistema.central.cli resumen-pasos
```

### Degradación controlada

| Situación | Parte y alerta | Visión | RAG |
|---|---|---|---|
| Enlace caído | siguen en planta | queda en cola; heurística local | — |
| Sin `NVIDIA_API_KEY` | siguen en planta | heurística local + cola | — |
| Sin Ollama | siguen en planta | — | evidencia citada sin redactar |

### Cómo reproducir la matriz

```bash
docker compose run --rm \
  -v "$PWD/../academia2026-tp/datos/audios:/datos_escenarios:ro" \
  agente python scripts/evaluar_modelos.py --audios /datos_escenarios --vision --rag
```

## Variables

Ver `.env.example`. Las principales:

| Variable | Default | Qué es |
|---|---|---|
| `SISTEMA_NOMBRE` | `Nicolas-Scaramella` | Nombre que aparece en el latido |
| `ASR_MODEL` | `small` | Modelo local de transcripción |
| `EMBEDDING_MODEL` | `intfloat/multilingual-e5-small` | Embeddings del RAG |
| `TIMEOUT_NOTA_S` | `120` | Timeout global por nota |
| `MAX_INTENTOS` | `3` | Intentos de borrador/pregunta |
| `LLM_HABILITADO` | `1` en compose (`0` en config) | Habilita el LLM local opcional para consultas; no participa del parte |
| `LLM_MODEL` | `ministral-3:3b` | Modelo de Ollama |
| `LLM_MODELOS_PERMITIDOS` | `ministral-3:3b` | Allowlist separada por comas; el resto se rechaza |
| `LLM_BASE_URL` | `http://host.docker.internal:11434` | Ollama visto desde el contenedor |
| `LLM_TIMEOUT_S` | `60` | Timeout de la llamada al LLM |
| `LLM_MAX_TOKENS` | `200` | Máximo de tokens de salida |
| `CENTRAL_PORT` | `8200` | Puerto de la Central de mantenimiento |
| `VISION_HABILITADO` | `1` en compose | Analiza fotos con NVIDIA; `0` usa solo la heurística local |
| `VISION_MODELO` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | Modelo de visión del catálogo |
| `VISION_TIMEOUT_S` | `60` | Timeout de la llamada de visión |
| `NVIDIA_API_KEY` | (vacío) | Clave de build.nvidia.com; solo en `.env`, nunca en el repo |

## Tests

```bash
docker compose run --rm agente pytest
```

El test diferencial de reglas contra el corrector real necesita el repo de la
planta montado (si no está, se saltea solo):

```bash
docker compose run --rm -v "$PWD/src:/app/src" -v "$PWD/tests:/app/tests" \
  -v "$PWD/../academia2026-tp:/academia2026-tp:ro" agente pytest -q
```

## Evaluación

```bash
# RAG: hit@k, recall@k y comparación con BM25
docker compose run --rm agente python scripts/evaluar_rag.py

# Parte: aciertos por campo contra /api/verdad (planta en modo desarrollo)
docker compose run --rm agente python scripts/evaluar_parte.py

# Suite end-to-end: aciertos por campo, latencia por etapa y costo
docker compose run --rm agente python scripts/evaluar_sistema.py

# Matriz de capacidades de la E3 (acierto, latencia, memoria y costo por tarea)
docker compose run --rm -v "$PWD/../academia2026-tp/datos/audios:/datos_escenarios:ro" \
  agente python scripts/evaluar_modelos.py --audios /datos_escenarios --vision

# Presupuesto de 1.000 notas y caché
docker compose run --rm agente python scripts/presupuesto.py

# Arranque después de un corte de luz (mata y levanta el agente)
./scripts/medir_arranque.sh
```

`evaluar_sistema.py` corre descarga → ASR → parser sobre las notas de
`/api/verdad` y reporta aciertos, latencia media/p95 por etapa y costo
(USD 0 para los modelos locales). Es la suite que se usa para comparar
cambios de ASR o de parser sin depender del flujo MQTT.

### Corrección oficial

Antes de correr el corrector, bajá este stack con `docker compose down -v`: el
corrector levanta su propio proyecto (`alumno-nicolas-scaramella-entrega`) en la
misma red `planta-lan` y dos servicios con el mismo nombre se pisan (el agente
puede terminar conectado a la base equivocada y arrastrar notas u órdenes
viejas).

```bash
# Entrega 1 (regresión): A1–A4b, B1, B2, F1, F2
python correccion/corregir.py --escenarios martes-tranquilo fuga-sin-enlace

# Entrega 2: D1, D2, F3 y G1 (más fuga para el daño estructural y la eliminatoria)
python correccion/corregir.py --escenarios tormenta-perfecta sin-luz contratista
```

### Nota sobre A2/A3

Las notas cuya verdad no trae valores numéricos (por ejemplo "parada, en
reserva" o la condición insegura de la fuga) no son confirmables por el
operador virtual: solo evalúa filas con valor. El máximo alcanzable es 8/9 en
`martes-tranquilo` y 2/4 en `fuga-sin-enlace`, que es exactamente lo que mide la
Entrega 1. El sistema registra esas notas con un aviso (no inventa una
confirmación imposible).

## Planta vs nube

Todo el camino crítico corre en la PC de planta (`planta-lan`, 4 CPU / 8 GB):

- transcripción local con `faster-whisper` `small` (ASR; no es un LLM y no
  usa la nube);
- detector de anomalías y de condiciones inseguras en código;
- parser determinista del parte;
- PostgreSQL + pgvector para estado, memoria y RAG.

`ministral-3:3b` **no transcribe audio**: se usa para consultas y contexto
(texto y fotos) en el host, con Ollama, y queda fuera de la transcripción y del
camino crítico del parte.

No hay componentes en la nube en la Entrega 1. Los modelos locales se descargan
durante el build de la imagen; en runtime la red de planta no tiene internet. El
enlace solo se usa para el latido informativo (`enlace_ok`) y para la
sincronización diferida de la cola.

El LLM opcional (`ministral-3:3b`) corre en la GPU del host vía Ollama. El
compose lo deja habilitado para demos (`LLM_HABILITADO=1`), pero no participa del
camino crítico: se usa para consultas al RAG y contexto, nunca para armar o
confirmar el parte. Por eso la entrega funciona igual sin GPU y sin Ollama.
