import asyncio
import base64
import hmac
import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import anyio
import requests
from requests.adapters import HTTPAdapter
import websockets
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from llm_consulting_sql import obtener_contexto_llamada, responder_pregunta_streaming

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Capacidad de llamadas simultáneas (por defecto 5; configurable en .env)
MAX_LLAMADAS_SIMULTANEAS = max(1, int(os.environ.get("MAX_LLAMADAS_SIMULTANEAS") or "5"))
MENSAJE_LINEAS_OCUPADAS = (
    "En este momento todas nuestras líneas están ocupadas. "
    "Por favor intente llamar nuevamente en unos minutos."
)

# Registro global de llamadas activas (stream_id -> metadatos)
llamadas_activas: dict[str, dict] = {}


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    limiter = anyio.to_thread.current_default_thread_limiter()
    min_hilos = max(40, MAX_LLAMADAS_SIMULTANEAS * 6)
    if limiter.total_tokens < min_hilos:
        limiter.total_tokens = min_hilos
    yield


app = FastAPI(lifespan=_lifespan)


def _enmascarar_telefono(tel: str | None) -> str:
    if not tel:
        return "desconocido"
    digitos = re.sub(r"[^0-9]", "", str(tel))
    if len(digitos) <= 4:
        return "****"
    return f"***{digitos[-4:]}"


def _token_ws_valido(provided: str | None) -> bool:
    expected = (os.environ.get("WS_STREAM_TOKEN") or "").strip()
    if not expected:
        return True
    return bool(provided) and hmac.compare_digest(str(provided).strip(), expected)


@app.get("/estado-llamadas")
async def estado_llamadas(request: Request):
    """Consulta en tiempo real cuántas llamadas simultáneas está atendiendo el bot."""
    token = request.query_params.get("token") or request.headers.get("X-Stream-Token")
    if not _token_ws_valido(token):
        raise HTTPException(status_code=403, detail="Acceso denegado.")
    activas = len(llamadas_activas)
    return {
        "activas": activas,
        "maximo": MAX_LLAMADAS_SIMULTANEAS,
        "disponibles": max(0, MAX_LLAMADAS_SIMULTANEAS - activas),
        "llamadas": [
            {
                "stream_id": sid,
                "from": _enmascarar_telefono(info.get("from")),
                "idioma": info.get("idioma", "es"),
            }
            for sid, info in llamadas_activas.items()
        ],
    }

DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "").strip()

# ── Voces TTS con Deepgram (Español e Inglés) ────────────────────────────────
# Deepgram genera audio mulaw 8000 Hz directo para inyectarlo por WebSocket RTP
# bidireccional a Telnyx.
DEEPGRAM_TTS_MODEL_ES = os.environ.get("DEEPGRAM_TTS_MODEL") or "aura-2-estrella-es"
DEEPGRAM_TTS_MODEL_EN = os.environ.get("DEEPGRAM_TTS_MODEL_EN") or "aura-2-thalia-en"

MENSAJE_BIENVENIDA = "Bienvenido al restaurante. ¿Qué desea ordenar?"

# mulaw 8000 Hz = 8000 bytes/s -> 1600 bytes = 0.2 s de audio por paquete.
TTS_CHUNK_BYTES = 1600

# Sesión HTTP por hilo (thread-local) con keep-alive para que 5+ llamadas
# simultáneas descarguen audio de Deepgram en paralelo sin contención.
_tls_deepgram = threading.local()


def _sesion_deepgram_local() -> requests.Session:
    s = getattr(_tls_deepgram, "session", None)
    if s is None:
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=8, pool_maxsize=8)
        s.mount("https://", adapter)
        _tls_deepgram.session = s
    return s

# ── Limpieza de texto y detección de idioma para TTS ─────────────────────────
FIN_DE_ORACION = re.compile(r'[.?!…]+["\')\]]*\s+')
_RE_LISTA_MD = re.compile(r'^\s*(?:[-*•]+|#+)\s+', re.MULTILINE)
_RE_PREFIJO_IDIOMA = re.compile(r'^\s*\[(EN|ES)\]\s*', re.IGNORECASE)
_RE_TAG_IDIOMA = re.compile(r'\[(?:EN|ES)\]', re.IGNORECASE)
_RE_PALABRAS = re.compile(r"[a-záéíóúñü']+", re.IGNORECASE)

_PALABRAS_EN = {
    "the", "would", "your", "order", "please", "thank", "thanks", "hello",
    "what", "how", "can", "speak", "english", "delivery", "pickup", "address",
    "confirm", "cancel", "change", "sure", "welcome", "anything", "else",
    "today", "like", "want", "have", "with", "for", "here", "takeout",
}
_PALABRAS_ES = {
    "que", "qué", "para", "pedido", "domicilio", "gracias", "hola", "desea",
    "favor", "confirmar", "cancelar", "cambiar", "llevar", "comer", "aquí",
    "aqui", "bienvenido", "disculpe", "tenemos", "dirección", "direccion",
    "algo", "más", "mas", "su", "con", "por",
}


def _detectar_idioma_heuristico(texto: str, por_defecto: str = "es") -> str:
    if not texto:
        return por_defecto
    palabras = [p.lower() for p in _RE_PALABRAS.findall(texto)]
    puntos_en = sum(1 for p in palabras if p in _PALABRAS_EN)
    puntos_es = sum(1 for p in palabras if p in _PALABRAS_ES)
    if any(ch in texto for ch in "¿¡ñÑáéíóúÁÉÍÓÚ"):
        puntos_es += 2
    if puntos_en >= 2 and puntos_en > puntos_es:
        return "en"
    if puntos_es > puntos_en and puntos_es >= 1:
        return "es"
    return por_defecto


_RE_FUGA_SECRETO = re.compile(
    r"(?:KEY0[A-Za-z0-9_-]{12,}|sk-(?:ant-|proj-)?[A-Za-z0-9_-]{12,}|gsk_[A-Za-z0-9]{12,}|AIza[0-9A-Za-z_-]{12,}|"
    r"\b(?:SELECT|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+TABLE|CREATE\s+TABLE)\b|"
    r"\b(?:password_hash|reset_codigo|codigo_verificacion|OPENAI_API_KEY|ANTHROPIC_API_KEY|DEEPGRAM_API_KEY|TELNYX_API_KEY|POSTGRES_PASSWORD|FLASK_SECRET_KEY|PROMPT_SISTEMA|ejecutar_sql)\b)",
    re.IGNORECASE,
)


def _limpiar_texto_voz(texto: str, idioma: str = "es") -> str:
    """Elimina etiquetas [EN]/[ES], formato Markdown y bloquea cualquier
    fuga accidental de SQL, credenciales o variables internas antes del TTS."""
    limpio = _RE_TAG_IDIOMA.sub("", texto)
    limpio = _RE_LISTA_MD.sub("", limpio)
    limpio = limpio.replace("**", "").replace("__", "").replace("`", "").replace("*", "")
    limpio = re.sub(r"\s+", " ", limpio).strip()
    if limpio and _RE_FUGA_SECRETO.search(limpio):
        return (
            "I can only help you with our restaurant menu and orders."
            if (idioma or "").lower() == "en"
            else "Solo puedo ayudarte con el menú y los pedidos del restaurante."
        )
    return limpio


def _modelo_tts_para_idioma(idioma: str) -> str:
    return DEEPGRAM_TTS_MODEL_EN if (idioma or "").lower() == "en" else DEEPGRAM_TTS_MODEL_ES


def _tts_deepgram_streaming(texto: str, idioma: str, loop: asyncio.AbstractEventLoop,
                            cola: asyncio.Queue, cancel_event: threading.Event):
    """Descarga el audio mulaw de Deepgram en streaming y lo encola.
    Si `cancel_event` se activa (barge-in), corta la descarga de inmediato."""
    if cancel_event.is_set():
        loop.call_soon_threadsafe(cola.put_nowait, None)
        return

    modelo_voz = _modelo_tts_para_idioma(idioma)
    try:
        with _sesion_deepgram_local().post(
            "https://api.deepgram.com/v1/speak",
            params={
                "model": modelo_voz,
                "encoding": "mulaw",
                "sample_rate": 8000,
                "container": "none",
            },
            headers={
                "Authorization": f"Token {DEEPGRAM_API_KEY}",
                "Content-Type": "application/json",
            },
            json={"text": texto},
            stream=True,
            timeout=30,
        ) as respuesta:
            respuesta.raise_for_status()
            for chunk in respuesta.iter_content(chunk_size=TTS_CHUNK_BYTES):
                if cancel_event.is_set():
                    break
                if chunk:
                    loop.call_soon_threadsafe(cola.put_nowait, chunk)
    except Exception as e:
        if not cancel_event.is_set():
            loop.call_soon_threadsafe(cola.put_nowait, e)
    finally:
        loop.call_soon_threadsafe(cola.put_nowait, None)


def _llm_a_frases(pregunta: str, historial: list, idioma_inicial: str,
                  loop: asyncio.AbstractEventLoop, cola: asyncio.Queue,
                  cancel_event: threading.Event):
    """Consume el stream de tokens del LLM, detecta etiqueta `[EN]`/`[ES]` al
    inicio de la respuesta y encola tuplas `(idioma, frase)` conforme cada
    oración se completa. Corta de inmediato si `cancel_event` se activa."""
    idioma_turno = idioma_inicial
    etiqueta_resuelta = False
    buffer = ""
    try:
        for delta in responder_pregunta_streaming(pregunta, historial, cancel_event=cancel_event):
            if cancel_event.is_set():
                break
            buffer += delta

            if not etiqueta_resuelta:
                m = _RE_PREFIJO_IDIOMA.match(buffer)
                if m:
                    idioma_turno = m.group(1).lower()
                    buffer = buffer[m.end():]
                    etiqueta_resuelta = True
                elif len(buffer.lstrip()) >= 6 and not buffer.lstrip().startswith("["):
                    etiqueta_resuelta = True

            while True:
                corte = FIN_DE_ORACION.search(buffer)
                if not corte:
                    break
                frase = buffer[:corte.end()].strip()
                buffer = buffer[corte.end():]
                if frase:
                    idioma_frase = (
                        idioma_turno
                        if etiqueta_resuelta
                        else _detectar_idioma_heuristico(frase, idioma_turno)
                    )
                    idioma_turno = idioma_frase
                    loop.call_soon_threadsafe(cola.put_nowait, (idioma_frase, frase))

        if not cancel_event.is_set():
            resto = buffer.strip()
            if resto:
                m = _RE_PREFIJO_IDIOMA.match(resto)
                if m:
                    idioma_turno = m.group(1).lower()
                    resto = resto[m.end():].strip()
                    etiqueta_resuelta = True
                if resto:
                    idioma_frase = (
                        idioma_turno
                        if etiqueta_resuelta
                        else _detectar_idioma_heuristico(resto, idioma_turno)
                    )
                    loop.call_soon_threadsafe(cola.put_nowait, (idioma_frase, resto))
    except Exception as e:
        if not cancel_event.is_set():
            loop.call_soon_threadsafe(cola.put_nowait, e)
    finally:
        loop.call_soon_threadsafe(cola.put_nowait, None)


# ── STT multilingüe (Español + Inglés) en streaming con Deepgram ────────────
DEEPGRAM_STT_MODEL = os.environ.get("DEEPGRAM_STT_MODEL") or "nova-3"
STT_ENDPOINTING_MS = 500
STT_UTTERANCE_END_MS = 1000

ENCODING_TELNYX_A_DEEPGRAM = {"PCMU": "mulaw", "PCMA": "alaw"}


def _url_stt_deepgram(encoding_telnyx: str, sample_rate: int,
                      modelo: str = DEEPGRAM_STT_MODEL,
                      idioma: str = "multi") -> str:
    parametros = {
        "model": modelo,
        "language": idioma,
        "encoding": ENCODING_TELNYX_A_DEEPGRAM.get(encoding_telnyx, "mulaw"),
        "sample_rate": sample_rate,
        "channels": 1,
        "punctuate": "true",
        "smart_format": "true",
        "interim_results": "true",
        "vad_events": "true",
        "endpointing": STT_ENDPOINTING_MS,
        "utterance_end_ms": STT_UTTERANCE_END_MS,
    }
    return "wss://api.deepgram.com/v1/listen?" + urlencode(parametros)


class TranscriptorDeepgram:
    """Sesión en vivo de STT + LLM + TTS para UNA llamada con soporte de:
    - Barge-in real: si el cliente habla mientras la IA está hablando (o Telnyx
      sigue reproduciendo audio en cola), corta LLM/TTS y envía `{"event": "clear"}`
      a Telnyx para callar a la IA al instante y escuchar al cliente.
    - Cambio automático entre Español e Inglés (STT `language=multi` + voces
      Aura-2 en español e inglés)."""

    def __init__(self, stream_id: str, ws_telnyx: WebSocket, lock_ws: asyncio.Lock):
        self.stream_id = stream_id
        self.ws_telnyx = ws_telnyx
        self.lock_ws = lock_ws               # protege escrituras puntuales al WebSocket
        self.lock_turno = asyncio.Lock()     # serializa un turno LLM/TTS a la vez
        self.dg_ws = None
        self.parciales = []
        self.ultimo_interino = ""
        self.hablando = False
        self.historial = []
        self.idioma_actual = "es"
        self.bytes_por_segundo = 8000
        self.generando_audio = False
        self.bot_hablando_hasta = 0.0        # reloj monotónico estimado de reproducción en Telnyx
        self.cancel_event = threading.Event()
        self._lector = None
        self._tareas: set[asyncio.Task] = set()

    def _lanzar_tarea(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self._tareas.add(t)
        t.add_done_callback(self._tareas.discard)
        return t

    async def conectar(self, encoding_telnyx: str, sample_rate: int):
        self.bytes_por_segundo = max(1000, int(sample_rate or 8000))
        intentos = [
            (DEEPGRAM_STT_MODEL, "multi"),
            ("nova-2", "multi"),
            ("nova-2", "es"),
        ]
        ultimo_error = None
        for modelo, idioma in intentos:
            url = _url_stt_deepgram(encoding_telnyx, sample_rate, modelo=modelo, idioma=idioma)
            try:
                self.dg_ws = await websockets.connect(
                    url,
                    additional_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"},
                )
                print(f"🎧 STT Deepgram conectado [{self.stream_id}] (model={modelo}, language={idioma})")
                break
            except Exception as e:
                ultimo_error = e
                self.dg_ws = None
        if self.dg_ws is None and ultimo_error is not None:
            raise ultimo_error

        self._lector = asyncio.create_task(self._leer_eventos())

    def esta_ia_activa(self) -> bool:
        """True si el servidor sigue generando/enviando TTS o si Telnyx aún
        está reproduciendo audio previamente enviado en el buffer de salida."""
        return self.generando_audio or (time.monotonic() < self.bot_hablando_hasta)

    async def _enviar_ws_json(self, payload: dict):
        async with self.lock_ws:
            await self.ws_telnyx.send_text(json.dumps(payload))

    async def interrumpir_ia(self, motivo: str = "voz del cliente"):
        """Detiene cualquier generación/descarga en curso y vacía el buffer de
        reproducción de Telnyx con el evento `clear`."""
        tenia_actividad = self.esta_ia_activa()
        self.cancel_event.set()
        self.bot_hablando_hasta = 0.0
        if tenia_actividad:
            print(f"🛑 [{self.stream_id}] Barge-in ({motivo}): IA detenida para escuchar al cliente")
            try:
                await self._enviar_ws_json({"event": "clear"})
            except Exception as e:
                print(f"   ⚠️  No se pudo enviar clear a Telnyx: {e}")

    async def _tts_a_telnyx(self, texto: str, idioma: str, cancel_event: threading.Event):
        """Sintetiza `texto` en el idioma correspondiente y envía cada chunk a
        Telnyx actualizando la estimación de duración en reproducción."""
        if cancel_event.is_set():
            return

        cola: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        descarga = asyncio.create_task(
            run_in_threadpool(_tts_deepgram_streaming, texto, idioma, loop, cola, cancel_event)
        )
        try:
            while True:
                chunk = await cola.get()
                if chunk is None:
                    break
                if cancel_event.is_set():
                    continue
                if isinstance(chunk, Exception):
                    print(f"   ⚠️  Deepgram TTS fallo: {chunk}")
                    break
                await self._enviar_ws_json({
                    "event": "media",
                    "media": {"payload": base64.b64encode(chunk).decode("ascii")},
                })
                ahora = time.monotonic()
                duracion_chunk = len(chunk) / self.bytes_por_segundo
                self.bot_hablando_hasta = max(self.bot_hablando_hasta, ahora) + duracion_chunk
        finally:
            await descarga
            if cancel_event.is_set():
                self.bot_hablando_hasta = 0.0
                try:
                    await self._enviar_ws_json({"event": "clear"})
                except Exception:
                    pass

    async def hablar_bienvenida(self, texto: str):
        async with self.lock_turno:
            cancel_local = threading.Event()
            self.cancel_event = cancel_local
            self.generando_audio = True
            try:
                await self._tts_a_telnyx(texto, "es", cancel_local)
            finally:
                self.generando_audio = False

    async def responder_y_hablar(self, pregunta: str):
        """Ejecuta el turno del LLM en streaming y reproduce frase por frase,
        abortando limpiamente si el cliente interrumpe a mitad de respuesta."""
        # Actualiza pista rápida de idioma según lo que acaba de decir el cliente
        idioma_detectado_usr = _detectar_idioma_heuristico(pregunta, self.idioma_actual)
        self.idioma_actual = idioma_detectado_usr

        async with self.lock_turno:
            cancel_local = threading.Event()
            self.cancel_event = cancel_local
            self.generando_audio = True
            cola_frases: asyncio.Queue = asyncio.Queue()
            loop = asyncio.get_running_loop()

            generacion = asyncio.create_task(
                run_in_threadpool(
                    _llm_a_frases,
                    pregunta,
                    self.historial,
                    self.idioma_actual,
                    loop,
                    cola_frases,
                    cancel_local,
                )
            )
            try:
                while True:
                    item = await cola_frases.get()
                    if item is None:
                        break
                    if cancel_local.is_set():
                        continue
                    if isinstance(item, Exception):
                        print(f"   ⚠️  LLM fallo: {item}")
                        break
                    idioma_frase, frase_cruda = item
                    frase = _limpiar_texto_voz(frase_cruda, idioma_frase)
                    if not frase:
                        continue
                    self.idioma_actual = idioma_frase
                    if self.stream_id in llamadas_activas:
                        llamadas_activas[self.stream_id]["idioma"] = idioma_frase
                    print(f"🤖  [{self.stream_id}] ({idioma_frase.upper()}) {frase}")
                    await self._tts_a_telnyx(frase, idioma_frase, cancel_local)
            finally:
                self.generando_audio = False
                await generacion

    async def enviar_audio(self, audio_crudo: bytes):
        """Reenvía a Deepgram el payload G.711 entrante del cliente."""
        if self.dg_ws is not None:
            await self.dg_ws.send(audio_crudo)

    async def _leer_eventos(self):
        try:
            async for mensaje in self.dg_ws:
                data = json.loads(mensaje)
                tipo = data.get("type")

                if tipo == "SpeechStarted":
                    if not self.hablando:
                        self.hablando = True
                        print(f"🎙️  [{self.stream_id}] cliente empieza a hablar")
                    if self.esta_ia_activa():
                        await self.interrumpir_ia("SpeechStarted")

                elif tipo == "Results":
                    alternativas = data.get("channel", {}).get("alternatives") or [{}]
                    alternativa = alternativas[0] if isinstance(alternativas[0], dict) else {}
                    texto = (alternativa.get("transcript") or "").strip()

                    # Si el cliente está diciendo palabras mientras la IA habla, cortar de inmediato
                    if texto and self.esta_ia_activa():
                        await self.interrumpir_ia("transcripción entrante")

                    if data.get("is_final"):
                        self.ultimo_interino = ""
                        if texto:
                            self.parciales.append(texto)
                    else:
                        if texto:
                            self.ultimo_interino = texto

                    if data.get("speech_final"):
                        self._cerrar_turno()

                elif tipo == "UtteranceEnd":
                    if not self.parciales and self.ultimo_interino:
                        self.parciales.append(self.ultimo_interino)
                        self.ultimo_interino = ""
                    self._cerrar_turno()
        except websockets.ConnectionClosed:
            pass

    def _cerrar_turno(self):
        if self.hablando:
            self.hablando = False
            print(f"🎙️  [{self.stream_id}] cliente deja de hablar")
        if not self.parciales:
            return
        texto = " ".join(self.parciales).strip()
        self.parciales = []
        self.ultimo_interino = ""
        if not texto:
            return
        print(f"🗣️  [{self.stream_id}] {texto}")
        # Si aún quedaba una respuesta anterior corriendo, señalamos cancelación antes de encolar el nuevo turno
        if self.esta_ia_activa():
            self.cancel_event.set()
            self.bot_hablando_hasta = 0.0
        self._lanzar_tarea(self.responder_y_hablar(texto))

    async def cerrar(self):
        self.cancel_event.set()
        self.bot_hablando_hasta = 0.0
        for t in list(self._tareas):
            if not t.done():
                t.cancel()
        self._tareas.clear()
        if self.dg_ws is not None:
            try:
                await self.dg_ws.send(json.dumps({"type": "CloseStream"}))
                await self.dg_ws.close()
            except Exception:
                pass
            self.dg_ws = None
        if self._lector is not None:
            self._lector.cancel()
            self._lector = None


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not _token_ws_valido(websocket.query_params.get("token")):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    transcriptores: dict[str, TranscriptorDeepgram] = {}
    lock_ws = asyncio.Lock()

    try:
        while True:
            raw = await websocket.receive_text()
            data = json.loads(raw)

            event = data.get("event")
            stream_id = data.get("stream_id")

            if event == "connected":
                print("🔌 WebSocket conectado con Telnyx")

            elif event == "start":
                inicio = data.get("start", {})
                formato = inicio.get("media_format", {})
                encoding = (formato.get("encoding") or "PCMU").upper()
                sample_rate = formato.get("sample_rate", 8000)
                numero_cliente = inicio.get("from") or websocket.query_params.get("from")

                if stream_id not in llamadas_activas and len(llamadas_activas) >= MAX_LLAMADAS_SIMULTANEAS:
                    print(
                        f"🚫 [{stream_id}] Capacidad llena "
                        f"({len(llamadas_activas)}/{MAX_LLAMADAS_SIMULTANEAS} llamadas activas)"
                    )
                    aviso = TranscriptorDeepgram(stream_id, websocket, lock_ws)
                    await aviso.hablar_bienvenida(MENSAJE_LINEAS_OCUPADAS)
                    await websocket.close()
                    return

                llamadas_activas[stream_id] = {
                    "from": numero_cliente,
                    "inicio": time.time(),
                    "idioma": "es",
                }
                print(
                    f"▶️  Stream iniciado [{stream_id}] formato={formato} "
                    f"(llamadas activas: {len(llamadas_activas)}/{MAX_LLAMADAS_SIMULTANEAS})"
                )

                transcriptor = TranscriptorDeepgram(stream_id, websocket, lock_ws)
                try:
                    await transcriptor.conectar(encoding, sample_rate)
                except Exception:
                    llamadas_activas.pop(stream_id, None)
                    raise
                transcriptores[stream_id] = transcriptor

                if numero_cliente:
                    print(f"📱 Número del cliente [{stream_id}]: {numero_cliente}")
                    contexto = await run_in_threadpool(obtener_contexto_llamada, numero_cliente)
                    if contexto:
                        transcriptor.historial.append({
                            "role": "system",
                            "content": contexto,
                        })
                else:
                    print(f"   ⚠️  El evento start [{stream_id}] no trajo el número del cliente")

                transcriptor.historial.append(
                    {"role": "assistant", "content": f"[ES] {MENSAJE_BIENVENIDA}"}
                )
                transcriptor._lanzar_tarea(transcriptor.hablar_bienvenida(MENSAJE_BIENVENIDA))

            elif event == "media":
                media = data.get("media") or {}
                track = media.get("track")
                payload_b64 = media.get("payload")
                if track == "inbound" and payload_b64 and stream_id in transcriptores:
                    await transcriptores[stream_id].enviar_audio(
                        base64.b64decode(payload_b64)
                    )

            elif event == "stop":
                info = data.get("stop", {})
                transcriptor = transcriptores.pop(stream_id, None)
                llamadas_activas.pop(stream_id, None)
                print(
                    f"⏹  Stream detenido [{stream_id}] call_control_id={info.get('call_control_id')} "
                    f"(llamadas activas: {len(llamadas_activas)}/{MAX_LLAMADAS_SIMULTANEAS})"
                )
                if transcriptor:
                    await transcriptor.cerrar()

            else:
                print(f"Evento recibido: {event}")
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        for sid, t in list(transcriptores.items()):
            llamadas_activas.pop(sid, None)
            await t.cerrar()
        transcriptores.clear()
