# Arquitectura del Asistente de Voz — Bot de Restaurante

Análisis del flujo actual de una llamada, con el nombre de cada archivo, su
función, las latencias medidas de cada etapa y las limitaciones vigentes.

> El diagrama usa Mermaid. Se ve renderizado directamente en la vista previa
> de Markdown de VS Code (`Ctrl+Shift+V`) o en GitHub.

---

## Diagrama de flujo

```mermaid
flowchart LR
    cliente(["📞 Cliente<br/>(teléfono)"])

    subgraph telnyx["Telnyx (nube)"]
        speak["Media Streaming<br/>bidireccional (RTP)<br/>audio ⇄ mulaw 8 kHz"]
    end

    subgraph bot["bot_restaurante.py — Flask :5000"]
        webhook["/webhook<br/>• contesta la llamada<br/>• inicia el streaming"]
    end

    subgraph ws["ws_voicecall.py — FastAPI :8000 (/ws)"]
        stt["TranscriptorDeepgram<br/>STT streaming (nova-2)<br/>transcribe MIENTRAS habla<br/>endpointing + flag: hablando"]
        memoria["historial 🧠<br/>memoria de la llamada<br/>(uno por llamada, máx. 40 msgs)"]
        tts["_tts_deepgram_streaming()<br/>TTS Deepgram → mulaw<br/>inyecta audio al WebSocket"]
    end

    subgraph llm["llm_consulting_sql.py"]
        agente["LLM con tool-calling<br/>(API OpenAI-compatible:<br/>Groq o modelo local)<br/>tool: ejecutar_sql"]
    end

    db[("PostgreSQL<br/>Docker :5432<br/>mesas, productos,<br/>pedidos, detalle_pedido")]
    deepgram["API Deepgram<br/>/v1/speak (HTTP streaming)"]

    cliente -- "voz entrante" --> speak
    speak -- "webhook: call.initiated / answered" --> webhook
    webhook -- "streaming_start (wss)" --> speak
    speak -- "audio inbound (mulaw crudo,<br/>sin decodificar ni remuestrear)" --> stt
    stt -- "texto transcrito<br/>⏱ ~0.5 s tras callar (medido)" --> agente
    memoria <-- "turnos anteriores +<br/>queries y respuestas" --> agente
    agente -- "tool call: query SQL<br/>(SELECT e INSERT)" --> db
    db -- "filas resultado<br/>⏱ &lt;0.1 s" --> agente
    agente -- "oraciones en streaming<br/>⏱ ~0.9 s a la primera (medido)" --> tts
    tts -- "petición TTS" --> deepgram
    deepgram -- "chunks mulaw en streaming<br/>⏱ ~0.2 s al primer chunk" --> tts
    tts -- "chunks media (base64)" --> speak
    speak -- "voz del bot" --> cliente
```

---

## Descripción de cada componente

| Archivo | Rol | Función principal |
|---|---|---|
| **bot_restaurante.py** | Servidor **Flask** (`:5000`) | Recibe los webhooks de Telnyx. Contesta la llamada (`/actions/answer`) e inicia el media streaming bidireccional (`/actions/streaming_start` con `stream_bidirectional_mode="rtp"`). **Ya no hace TTS.** |
| **ws_voicecall.py** | Servidor **FastAPI** (`:8000`, endpoint `/ws`) | Corazón del sistema. Recibe el audio en vivo por WebSocket y lo reenvía **tal cual** (mulaw crudo, sin decodificar ni remuestrear) al STT en streaming de Deepgram, que transcribe *mientras* el cliente habla y detecta el fin del turno (endpointing, 300 ms). Al cerrar el turno dispara el LLM — pasándole el **historial de la llamada** — y sintetiza la voz con el TTS de Deepgram inyectándola de vuelta al WebSocket, frase por frase. |
| **llm_consulting_sql.py** | Lógica de LLM + base de datos | `responder_pregunta_streaming(pregunta, historial)`: **una sola conversación con tool-calling y memoria**. El LLM tiene la herramienta `ejecutar_sql` — la invoca cuando necesita datos de PostgreSQL (SELECT y también INSERT para registrar pedidos), puede corregir queries fallidas (hasta 3 iteraciones), y responde directo (1 sola inferencia) si no hace falta la BD. Usa el cliente `openai` con `base_url` configurable: funciona con Groq o con un **modelo local** (Ollama/LM Studio/vLLM) cambiando `LLM_BASE_URL`/`LLM_MODEL` en el `.env`. |
| **PostgreSQL** (Docker) | Base de datos | Tablas `mesas`, `productos`, `pedidos`, `detalle_pedido`. Se levanta con `Docker/docker-compose.yml`. |
| **Deepgram** | STT + TTS (externo) | **STT**: modelo `nova-2` en streaming por WebSocket — reemplazó a Whisper local (ya no se necesita GPU/CUDA ni decodificar el audio). **TTS**: convierte el texto de respuesta en audio mulaw 8 kHz (voz `aura-2-estrella-es`) — reemplazó al `/actions/speak` de Telnyx para reducir costos. |

---

## Memoria conversacional (historial por llamada) 🧠

Los LLM son **stateless**: no recuerdan nada entre peticiones. Antes de esta
mejora, cada turno se mandaba solo — el modelo veía "somos 4 personas" sin
saber que un turno atrás el cliente había pedido una pizza, y volvía a
preguntar desde cero.

Cómo funciona ahora:

- Cada llamada telefónica tiene **su propio** `historial` (una lista de
  mensajes), que vive en el `TranscriptorDeepgram` de esa llamada y **muere al
  colgar** — dos llamadas simultáneas no se mezclan.
- En cada turno, `responder_pregunta_streaming()` reenvía el historial completo
  al LLM y le agrega: la pregunta del cliente, las **tool calls con sus
  resultados** (así en turnos futuros recuerda números de mesa, precios e ids
  sin re-consultar), y la respuesta que se dijo por voz.
- El mensaje de bienvenida se siembra en el historial, para que el modelo sepa
  que ya saludó y no salude dos veces.
- Tope de **40 mensajes** (`MAX_MENSAJES_HISTORIAL`): en llamadas muy largas se
  descartan los turnos más viejos, cuidando no dejar un mensaje `tool` huérfano
  al inicio (la API lo rechazaría).

Verificado en vivo con el flujo completo de ordenar:
*"quiero una pizza pepperoni"* → *"¿para cuántas personas?"* → *"somos 4"* →
ofrece mesas → *"confirma mi pedido"* → hace los `INSERT` de `pedidos` y
`detalle_pedido` reutilizando el precio y el id del producto consultados dos
turnos atrás.

---

## Presupuesto de latencia (hasta que el cliente empieza a oír la respuesta)

Las etapas siguen siendo secuenciales, pero el LLM y el TTS trabajan en
**streaming solapado**: el bot empieza a hablar con la primera oración mientras
el LLM sigue generando el resto.

| # | Etapa | Dónde | Retraso aprox. |
|---|---|---|---|
| 1 | STT streaming: fin de turno detectado + transcripción ya lista (transcribe *mientras* habla) | `TranscriptorDeepgram` (endpointing 300 ms) | **~0.5 s** tras callar (medido) |
| 2 | LLM con tool-calling: decide el SQL → consulta PostgreSQL → primera oración de la respuesta | `responder_pregunta_streaming()` | **~0.9 s** (medido; ~1.05 s sin SQL) |
| 3 | Deepgram TTS **en streaming** (tiempo al primer chunk) | `_tts_deepgram_streaming()` | **~0.2 s** |
| | **TOTAL** (hasta la primera voz) | | **≈ 1.6-2 s** |

Antes de estas mejoras el mismo recorrido era: 0.7 s de VAD por silencio +
1-2 s de Whisper + dos llamadas batch a Groq + 5.7 s de TTS batch ≈ **8 s**.

Nota sobre la memoria: reenviar el historial en cada turno hace crecer el
prompt (más tokens de entrada), pero **no** agrega latencia perceptible — el
costo de entrada se procesa en paralelo y los turnos de una llamada son cortos.

### Nota sobre el TTS (mejora ya aplicada)

La primera versión de la integración con Deepgram usaba el REST `/v1/speak` en
modo **batch**: esperaba a que se generara TODO el audio antes de enviar el
primer byte a Telnyx (medido: **5.66 s** para una respuesta de ~10 s de audio).
Ahora se descarga en **streaming** (HTTP chunked) y cada chunk mulaw se reenvía
a Telnyx en cuanto llega: la voz empieza a sonar en **~0.2 s** (medido). Además
se usa una `requests.Session()` persistente para no repetir el handshake TLS.

---

## Limitaciones conocidas

Vigentes:

- **Sin barge-in** — si el cliente habla mientras el bot habla, el audio ya
  encolado en Telnyx sigue sonando. El flag `hablando` (en
  `TranscriptorDeepgram`, alimentado por los eventos de voz de Deepgram)
  todavía no está cableado para cortar el TTS. Con conversaciones multi-turno
  de ordenar, esta es ahora la mejora de experiencia más importante.
- **SQL sin restricciones** ⚠️ — el LLM ejecuta el SQL que genera tal cual,
  y ya hace `INSERT` reales para registrar pedidos; nada le impide un `DELETE`
  o `DROP`. Urge un usuario de BD con permisos mínimos (SELECT + INSERT solo
  en `pedidos`/`detalle_pedido`).
- **Memoria solo durante la llamada** — el historial muere al colgar. Si el
  mismo cliente vuelve a llamar, el bot no lo reconoce (se necesitaría
  persistencia ligada al número de teléfono).
- **Dependencia total de Deepgram** — STT y TTS van por la nube; sin internet
  estable el bot no funciona, y la voz del cliente pasa por un tercero.
- **Ya no se graba el audio de la llamada** — la grabación wav de depuración
  dependía de la decodificación a PCM16 que se eliminó junto con Whisper.
- **Sin reconexión automática** — si se cae el WebSocket de Deepgram o la
  conexión a PostgreSQL a mitad de llamada, no hay reintento.

Resueltas:

- ~~El LLM no recordaba la conversación~~ — **resuelto** con el historial por
  llamada (ver sección de memoria conversacional).
- ~~Whisper en la ruta crítica~~ — **resuelto**: el STT de Deepgram transcribe
  mientras el cliente habla; al callar, la transcripción ya está lista
  (~0.5 s). Ya no se necesita GPU, decodificar G.711 ni remuestrear 8k→16k.
- ~~Dos llamadas al LLM por respuesta~~ — **resuelto** con tool-calling en una
  sola conversación (y 1 sola inferencia cuando no hace falta SQL).
- ~~TTS no-streaming~~ — **resuelto**: el audio de Deepgram se reenvía a
  Telnyx chunk a chunk conforme se genera, con conexión keep-alive.

Ver [MEJORAS.md](MEJORAS.md) para las propuestas de optimización.
