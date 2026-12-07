# Posibles mejoras — Asistente de Voz

Propuestas de optimización, priorizadas por su impacto en el **tiempo de
respuesta** (~8 s actuales tras que el cliente termina de hablar). Ver el
desglose de latencia en [ARQUITECTURA.md](ARQUITECTURA.md).

La idea central: hoy **todas las etapas son secuenciales y "batch"** (cada una
espera el resultado completo de la anterior). Las mayores ganancias vienen de
**hacer streaming y solapar (pipeline) las etapas**.

---

## 🔴 Alta prioridad — atacan directamente los ~8 s

### 1. TTS en streaming en vez de batch ✅ IMPLEMENTADA
**Ahorro medido: ~5.5 s** (mucho mayor de lo estimado)

`deepgram_tts()` usaba el endpoint REST `/v1/speak` esperando **todo** el audio
(`respuesta.content`) antes de mandar el primer byte. Ahora
`_tts_deepgram_streaming()` descarga la respuesta con `stream=True` (HTTP
chunked) y reenvía cada chunk mulaw a Telnyx en cuanto Deepgram lo genera.

Medición real (respuesta de ~10 s de audio, voz `aura-2-estrella-es`):

| Modo | Tiempo hasta la primera voz |
|---|---|
| Batch (viejo) | **5.66 s** |
| Streaming (nuevo) | **0.20 s** |

### 2. Empezar a hablar en la primera frase (pipeline LLM → TTS)
**Ahorro estimado: ~1-2 s**

Hoy se espera la respuesta **completa** del LLM #2 antes de mandar nada a TTS.
En su lugar:

- Activar `stream=True` en la segunda llamada a Groq.
- Ir acumulando tokens y, en cuanto se cierra la **primera oración** (`.`, `?`,
  `!`), mandarla a Deepgram y reproducirla mientras el LLM sigue generando el
  resto.

### 3. Fusionar las dos llamadas al LLM en una (tool-calling) ✅ IMPLEMENTADA

`responder_pregunta_streaming()` ahora es **una sola conversación** con
function calling: el LLM tiene la herramienta `ejecutar_sql` y decide cuándo
consultar la base de datos. Además, el código migró del SDK de `groq` al
cliente `openai` con `base_url` configurable → **el mismo código corre con un
modelo local** (Ollama/LM Studio/llama.cpp/vLLM) cambiando solo `LLM_BASE_URL`
y `LLM_MODEL` en el `.env`.

Ganancias medidas:
- Saludos/cortesía ya no tocan la BD ni hacen segunda pasada: **1 sola
  inferencia** ("Hola, buenas tardes" → 1.05 s).
- Preguntas con SQL: **0.87-0.89 s** hasta la primera oración (antes 0.83 s con
  dos prompts separados — similar, porque el tool-calling sigue necesitando 2
  pasadas de inferencia cuando hay SQL; la mejora real ahí es robustez).
- Si la query falla, el LLM ve el error y puede **corregirla y reintentar**
  (hasta 3 iteraciones).

### 4. Reutilizar conexiones HTTP (keep-alive) ✅ IMPLEMENTADA (Deepgram)
**Ahorro estimado: ~0.3-0.8 s**

Cada llamada a Deepgram abría una conexión nueva (handshake TCP + TLS). Ahora
`ws_voicecall.py` usa un `requests.Session()` persistente (`sesion_deepgram`).
Groq ya usa su propio cliente global, así que esa parte ya estaba cubierta.

---

## 🟡 Media prioridad — mejoran latencia o experiencia

### 5. Ajustar el umbral de silencio del VAD ⚪ OBSOLETA
El VAD por energía se eliminó junto con Whisper: ahora el fin de turno lo
detecta el **endpointing de Deepgram** (300 ms de silencio, configurable en
`STT_ENDPOINTING_MS` de `ws_voicecall.py`).

### 6. STT más rápido ✅ IMPLEMENTADA (Deepgram streaming)
**Ahorro medido: ~1.5-2.5 s** (Whisper + VAD salieron de la ruta crítica)

Whisper fue reemplazado por el **STT en streaming de Deepgram** (`nova-2`):
`TranscriptorDeepgram` abre un WebSocket por llamada y le reenvía el audio
mulaw **crudo** de Telnyx (sin decodificar G.711 ni remuestrear 8k→16k —
todo eso se eliminó). Deepgram transcribe *mientras* el cliente habla, y al
callar la transcripción ya está lista: fin de turno detectado en **~0.56 s**
(medido con audio real). De paso:

- Ya no se necesita GPU/CUDA → queda **libre para un LLM local**.
- Se eliminaron `faster-whisper`, `torch`, `numpy` y `av` de requirements.
- El flag `hablando` ahora lo alimentan los eventos `SpeechStarted` /
  `speech_final` de Deepgram.

### 7. Barge-in (interrupción)
**Mejora de UX, no de latencia**

El flag `hablando` ya existe en `EstadoLlamada`. Cablearlo para que, cuando el
cliente empiece a hablar mientras el bot habla, se envíe un evento
`{"event": "clear"}` por el WebSocket y se cancele el `asyncio.Task` del TTS en
curso. Hace la conversación mucho más natural.

---

## 🟢 Baja prioridad — robustez y mantenimiento

### 8. Manejo de errores y reconexión
- `deepgram_tts()` ya captura excepciones, pero conviene un mensaje de voz de
  respaldo ("disculpe, no le entendí") si el LLM o Deepgram fallan.
- Reconexión automática si se cae la conexión a PostgreSQL (hoy `conn` es
  global y no se reintenta).

### 9. Sanitizar el SQL generado por el LLM
El LLM ejecuta SQL arbitrario directamente (`cursor.execute(query_sql)`).
Riesgo de queries destructivas (`DROP`, `DELETE` sin filtro). Conviene:
- Restringir a un usuario de BD con permisos de solo lectura donde aplique.
- Validar que la query no contenga sentencias peligrosas.

### 10. Configuración por variables de entorno
Mover a `.env` los valores hoy hardcodeados: `WHISPER_MODEL_SIZE`,
`WHISPER_DEVICE`, umbrales del VAD, `stream_url` del `streaming_start` en
`bot_restaurante.py` (hoy apunta a un dev tunnel fijo).

### 11. Métricas de latencia
Instrumentar cada etapa (STT, LLM #1, SQL, LLM #2, TTS) con `time.perf_counter()`
y loguear los tiempos, para medir el impacto real de cada mejora en lugar de
estimar.

---

## Resumen del impacto potencial

Con las mejoras #1, #2, #3, #4 y #6 aplicadas, el tiempo hasta que el cliente
empieza a oír la respuesta pasó de **~8 s** a **~1.6-2 s**: el turno se cierra
en ~0.5 s con la transcripción ya lista (STT streaming), el LLM produce la
primera oración en ~0.9 s y el TTS empieza a sonar ~0.2 s después.

| Mejora | Ahorro aprox. | Esfuerzo | Estado |
|---|---|---|---|
| #1 TTS streaming | **5.5 s (medido)** | Medio | ✅ Hecha |
| #2 Pipeline LLM→TTS por frase | 1-2 s (respuestas largas) | Medio | ✅ Hecha |
| #3 Tool-calling en una conversación | 1 pasada si no hay SQL | Medio-alto | ✅ Hecha |
| #4 Keep-alive HTTP (Deepgram) | 0.3-0.8 s | Bajo | ✅ Hecha |
| #5 Umbral VAD | — | — | ⚪ Obsoleta (endpointing de Deepgram) |
| #6 STT streaming (Deepgram) | **1.5-2.5 s (medido)** | Medio | ✅ Hecha |
