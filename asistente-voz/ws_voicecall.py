import asyncio
import base64
import hmac
import json
import os
import re
import threading
import time
import unicodedata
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


# ── Palabras clave para interrumpir a la IA (barge-in anti-ruido ES / EN) ───
# Mientras la IA está hablando, ruidos ambientales o ecos NO la detienen;
# únicamente se detiene si detecta alguna de estas palabras o frases clave.
PALABRAS_CLAVE_INTERRUPCION_ES: tuple[str, ...] = (
    # Detener / pausar
    "detente", "deten", "detener", "detenerte", "detengase", "de tente", "tente",
    "parale", "parate", "para ya", "para por favor", "esperate",
    "espera", "esperame", "espere", "espereme", "un momento", "un segundo", "un segundito",
    "aguanta", "alto", "basta", "ya basta", "pausa", "silencio", "callate",
    "dejame hablar", "deja hablar", "no hables",
    # Llamar atención / pedir que escuche
    "oye", "oyes", "oiga", "oigame", "ey",
    "escuchame", "escucharme", "escucha me", "escucha", "me escuchas", "escuchas",
    "disculpa", "disculpe", "perdon", "perdoname", "perdona", "permiteme", "permite", "con permiso",
    "a ver", "mira", "mire", "bueno", "atencion", "asistente", "asissta",
    # Pedir / corregir / cambiar / preguntar
    "quiero", "queria", "quisiera", "necesito", "pedir", "ordenar", "dame", "ponme",
    "agrega", "agregame", "agregar", "quita", "quitame", "quitar",
    "cambia", "cambiame", "cambiar", "cancela", "cancelame", "cancelar",
    "corregir", "equivocaste", "mejor no", "no quiero", "ya no", "no espera", "espera no",
    "pregunta", "preguntar", "tengo una pregunta", "otra cosa", "puedo hablar",
    "te digo", "repiteme", "repite", "otra vez", "mas despacio",
)

PALABRAS_CLAVE_INTERRUPCION_EN: tuple[str, ...] = (
    # Stop / pause / wait
    "stop", "stopping", "please stop", "no stop", "stop talking",
    "hold on", "hold up", "hang on", "wait", "waiting", "wait please", "no wait",
    "wait a second", "wait a minute", "wait up", "one second", "one moment",
    "just a second", "just a moment", "pause", "quiet", "shut up", "enough", "slow down",
    "let me speak", "let me talk",
    # Get attention / listen
    "listen", "listening", "listen to me", "hey", "excuse me", "excuse",
    "pardon", "pardon me", "sorry", "are you there", "can you hear me", "hear me",
    "assistant", "asissta", "look",
    # Order / change / ask / correct
    "i want", "i would like", "i'd like", "id like", "want to", "i need", "give me",
    "can i", "could i", "may i", "order",
    "add", "remove", "change", "cancel", "actually", "instead",
    "never mind", "nevermind", "wrong", "question", "i have a question",
    "repeat", "say that again", "tell you", "speak",
)

PALABRAS_CLAVE_INTERRUPCION: tuple[str, ...] = (
    PALABRAS_CLAVE_INTERRUPCION_ES + PALABRAS_CLAVE_INTERRUPCION_EN
)

# Palabras que por sí solas solo piden detener/pausar/escuchar (sin incluir aún el pedido)
_PALABRAS_SOLO_PAUSA: set[str] = {
    "detente", "deten", "detener", "detenerte", "detengase", "de", "tente",
    "parale", "parate", "para", "ya", "por", "favor", "espera", "esperame",
    "espere", "espereme", "esperate", "un", "momento", "segundo", "segundito",
    "aguanta", "alto", "basta", "pausa", "silencio", "callate", "dejame", "deja",
    "hablar", "no", "hables", "oye", "oyes", "oiga", "oigame", "ey",
    "escuchame", "escucharme", "escucha", "me", "escuchas", "disculpa", "disculpe",
    "perdon", "perdoname", "perdona", "permiteme", "permite", "con", "permiso",
    "a", "ver", "mira", "mire", "bueno", "atencion", "asistente", "asissta",
    "stop", "stopping", "please", "hold", "on", "up", "hang", "wait", "waiting",
    "second", "minute", "moment", "one", "just", "pause", "quiet", "shut",
    "enough", "slow", "down", "let", "speak", "talk", "talking", "listen",
    "listening", "to", "hey", "excuse", "pardon", "sorry", "are", "you", "there",
    "can", "hear", "assistant", "look",
}


def _normalizar_texto_clave(texto: str) -> str:
    if not texto:
        return ""
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", texto.lower())
        if unicodedata.category(c) != "Mn"
    )
    sin_acentos = sin_acentos.replace("’", "'").replace("`", "'")
    limpio = re.sub(r"[^a-z0-9'\s]+", " ", sin_acentos)
    return re.sub(r"\s+", " ", limpio).strip()


_RE_PALABRA_CLAVE_INTERRUPCION = re.compile(
    r"(?<!\w)(?:"
    + "|".join(
        re.escape(_normalizar_texto_clave(k))
        for k in sorted(set(PALABRAS_CLAVE_INTERRUPCION), key=len, reverse=True)
        if _normalizar_texto_clave(k)
    )
    + r")(?!\w)",
    re.IGNORECASE,
)


def _detectar_palabra_clave_interrupcion(texto: str) -> str | None:
    """Devuelve la palabra/frase clave de interrupción encontrada en `texto` (ES o EN),
    o `None` si el texto no contiene ninguna palabra clave."""
    normalizado = _normalizar_texto_clave(texto)
    if not normalizado:
        return None
    m = _RE_PALABRA_CLAVE_INTERRUPCION.search(normalizado)
    return m.group(0) if m else None


def _es_solo_interrupcion(texto: str) -> bool:
    """True si el cliente solo dijo una orden de pausa/atención (ej. 'detente',
    'oye', 'espera', 'stop', 'hold on') sin incluir todavía su pregunta o pedido."""
    normalizado = _normalizar_texto_clave(texto)
    if not normalizado:
        return False
    palabras = normalizado.split()
    return bool(palabras) and all(p in _PALABRAS_SOLO_PAUSA for p in palabras)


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
    r"\b(?:password_hash|reset_codigo|delete_codigo|codigo_verificacion|OPENAI_API_KEY|ANTHROPIC_API_KEY|DEEPGRAM_API_KEY|TELNYX_API_KEY|POSTGRES_PASSWORD|FLASK_SECRET_KEY|PROMPT_SISTEMA|ejecutar_sql)\b)",
    re.IGNORECASE,
)


_RE_MONEDA_PREFIJO = re.compile(
    r"(?:(?:MXN|MX|US|USD)\s*)?\$\s*(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d{1,2}))?(?:\s*(?:MXN|USD|pesos\s+mexicanos|mexican\s+pesos|pesos?|d[oó]lares?|dollars?))?\b",
    re.IGNORECASE,
)
_RE_MONEDA_SUFIJO = re.compile(
    r"\b(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d{1,2}))?\s*(?:MXN|USD|US\s*dollars?|d[oó]lares?|dollars?|pesos\s*MXN|Mexican\s+pesos\s*MXN)\b",
    re.IGNORECASE,
)
_RE_PALABRA_DOLAR_ES = re.compile(r"\b(?:us\s*dollars?|dollars?|d[oó]lares|d[oó]lar|usd)\b", re.IGNORECASE)
_RE_PALABRA_DOLAR_EN = re.compile(r"\b(?:us\s*dollars?|dollars?|dollar|d[oó]lares|d[oó]lar|usd)\b", re.IGNORECASE)


def _formatear_monto_mxn(entero_raw: str, decimales_raw: str | None, idioma: str) -> str:
    entero = entero_raw.replace(",", "")
    centavos = 0
    if decimales_raw:
        centavos = int(decimales_raw.ljust(2, "0")[:2])
    es_en = (idioma or "").lower() == "en"
    if es_en:
        unidad = "Mexican peso" if entero == "1" and centavos == 0 else "Mexican pesos"
        if centavos > 0:
            c_unit = "cent" if centavos == 1 else "cents"
            return f"{entero} {unidad} and {centavos} {c_unit}"
        return f"{entero} {unidad}"
    unidad = "peso" if entero == "1" and centavos == 0 else "pesos"
    if centavos > 0:
        c_unit = "centavo" if centavos == 1 else "centavos"
        return f"{entero} {unidad} con {centavos} {c_unit}"
    return f"{entero} {unidad}"


def _normalizar_moneda_mxn(texto: str, idioma: str = "es") -> str:
    """Convierte cualquier símbolo `$`, `MXN`, `USD` o mención de dólares/dollars
    a pesos mexicanos hablados para que Deepgram TTS NUNCA diga dólares."""
    if not texto:
        return texto
    es_en = (idioma or "").lower() == "en"
    res = _RE_MONEDA_PREFIJO.sub(lambda m: _formatear_monto_mxn(m.group(1), m.group(2), idioma), texto)
    res = _RE_MONEDA_SUFIJO.sub(lambda m: _formatear_monto_mxn(m.group(1), m.group(2), idioma), res)
    if es_en:
        res = _RE_PALABRA_DOLAR_EN.sub("Mexican pesos", res)
        res = re.sub(r"\bMexican\s+pesos(?:\s+Mexican\s+pesos|\s+pesos|\s+MXN)+\b", "Mexican pesos", res, flags=re.IGNORECASE)
    else:
        res = _RE_PALABRA_DOLAR_ES.sub("pesos", res)
        res = re.sub(r"\bpesos(?:\s+pesos|\s+MXN)+\b", "pesos", res, flags=re.IGNORECASE)
    res = res.replace("$", "")
    return re.sub(r"\s+", " ", res).strip()


def _limpiar_texto_voz(texto: str, idioma: str = "es") -> str:
    """Elimina etiquetas [EN]/[ES], formato Markdown, normaliza precios a pesos
    mexicanos (MXN) y bloquea cualquier fuga accidental de SQL o credenciales."""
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
    return _normalizar_moneda_mxn(limpio, idioma)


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
    - Barge-in por palabras clave (ES/EN): ignora ruidos ambientales mientras la IA
      habla y solo la detiene (cortando LLM/TTS + `{"event": "clear"}` a Telnyx)
      cuando el cliente pronuncia una palabra clave de interrupción.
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
        self.ultimo_audio_enviado = 0.0      # última vez que se envió audio a Telnyx
        self.marcas_pendientes: set[str] = set()
        self._mark_seq = 0
        self.interrupcion_autorizada = False
        self.esperando_cliente = False
        self._ack_silencio_task: asyncio.Task | None = None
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
        return (
            self.generando_audio
            or bool(self.marcas_pendientes)
            or (time.monotonic() < self.bot_hablando_hasta)
        )

    def registrar_mark_completado(self, nombre_marca: str | None):
        if nombre_marca:
            self.marcas_pendientes.discard(nombre_marca)
        if not self.marcas_pendientes and not self.generando_audio:
            self.bot_hablando_hasta = 0.0

    def _cancelar_ack_silencio(self):
        if self._ack_silencio_task is not None and not self._ack_silencio_task.done():
            self._ack_silencio_task.cancel()
        self._ack_silencio_task = None

    async def _enviar_ws_json(self, payload: dict):
        async with self.lock_ws:
            await self.ws_telnyx.send_text(json.dumps(payload))

    async def interrumpir_ia(self, motivo: str = "voz del cliente"):
        """Detiene cualquier generación/descarga en curso y vacía el buffer de
        reproducción de Telnyx con el evento `clear` de forma atómica."""
        self.cancel_event.set()
        self._cancelar_ack_silencio()
        print(f"🛑 [{self.stream_id}] Barge-in ({motivo}): IA detenida para escuchar al cliente")
        try:
            async with self.lock_ws:
                self.marcas_pendientes.clear()
                self.bot_hablando_hasta = 0.0
                await self.ws_telnyx.send_text(json.dumps({"event": "clear"}))
        except Exception as e:
            self.marcas_pendientes.clear()
            self.bot_hablando_hasta = 0.0
            print(f"   ⚠️  No se pudo enviar clear a Telnyx: {e}")

    async def _confirmar_escucha_si_silencio(self, idioma: str):
        """Si el cliente solo dijo 'detente'/'espera'/'stop' y permanece en silencio
        2.2 segundos esperando confirmación, responde brevemente que está escuchando."""
        try:
            await asyncio.sleep(2.2)
            if not self.esperando_cliente or self.hablando or self.esta_ia_activa():
                return
            self.esperando_cliente = False
            frase_ack = "Yes, I'm listening." if idioma == "en" else "Sí, dime, te escucho."
            print(f"🤖  [{self.stream_id}] ({idioma.upper()}) {frase_ack}")
            async with self.lock_turno:
                cancel_local = threading.Event()
                self.cancel_event = cancel_local
                self.interrupcion_autorizada = False
                self.generando_audio = True
                try:
                    await self._tts_a_telnyx(frase_ack, idioma, cancel_local)
                finally:
                    self.generando_audio = False
        except asyncio.CancelledError:
            pass

    async def _tts_a_telnyx(self, texto: str, idioma: str, cancel_event: threading.Event):
        """Sintetiza `texto` en el idioma correspondiente y envía cada chunk a
        Telnyx verificando cancelación dentro de `lock_ws` para corte instantáneo."""
        if cancel_event.is_set():
            return

        cola: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        descarga = asyncio.create_task(
            run_in_threadpool(_tts_deepgram_streaming, texto, idioma, loop, cola, cancel_event)
        )
        envio_audio = False
        try:
            while True:
                if cancel_event.is_set():
                    break
                try:
                    chunk = await asyncio.wait_for(cola.get(), timeout=0.05)
                except asyncio.TimeoutError:
                    continue
                if chunk is None:
                    break
                if cancel_event.is_set():
                    break
                if isinstance(chunk, Exception):
                    print(f"   ⚠️  Deepgram TTS fallo: {chunk}")
                    break
                payload_media = json.dumps({
                    "event": "media",
                    "media": {"payload": base64.b64encode(chunk).decode("ascii")},
                })
                async with self.lock_ws:
                    if cancel_event.is_set():
                        break
                    await self.ws_telnyx.send_text(payload_media)
                    ahora = time.monotonic()
                    duracion_chunk = len(chunk) / self.bytes_por_segundo
                    if not envio_audio:
                        self.bot_hablando_hasta = max(self.bot_hablando_hasta, ahora) + duracion_chunk + 0.45
                    else:
                        self.bot_hablando_hasta = max(self.bot_hablando_hasta, ahora) + duracion_chunk
                    self.ultimo_audio_enviado = ahora
                    envio_audio = True

            if envio_audio and not cancel_event.is_set():
                self._mark_seq += 1
                mark_name = f"tts-{self._mark_seq}"
                async with self.lock_ws:
                    if not cancel_event.is_set():
                        self.marcas_pendientes.add(mark_name)
                        await self.ws_telnyx.send_text(
                            json.dumps({"event": "mark", "mark": {"name": mark_name}})
                        )
        finally:
            if cancel_event.is_set():
                try:
                    await asyncio.wait_for(descarga, timeout=0.25)
                except (asyncio.TimeoutError, Exception):
                    pass
                try:
                    async with self.lock_ws:
                        self.marcas_pendientes.clear()
                        self.bot_hablando_hasta = 0.0
                        await self.ws_telnyx.send_text(json.dumps({"event": "clear"}))
                except Exception:
                    pass
            else:
                await descarga

    async def hablar_bienvenida(self, texto: str):
        async with self.lock_turno:
            cancel_local = threading.Event()
            self.cancel_event = cancel_local
            self.interrupcion_autorizada = False
            self.generando_audio = True
            try:
                await self._tts_a_telnyx(texto, "es", cancel_local)
            finally:
                self.generando_audio = False

    async def responder_y_hablar(self, pregunta: str):
        """Ejecuta el turno del LLM en streaming y reproduce frase por frase,
        abortando limpiamente si el cliente interrumpe con una palabra clave."""
        # Actualiza pista rápida de idioma según lo que acaba de decir el cliente
        idioma_detectado_usr = _detectar_idioma_heuristico(pregunta, self.idioma_actual)
        self.idioma_actual = idioma_detectado_usr

        async with self.lock_turno:
            cancel_local = threading.Event()
            self.cancel_event = cancel_local
            self.interrupcion_autorizada = False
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
                    if cancel_local.is_set():
                        break
                    try:
                        item = await asyncio.wait_for(cola_frases.get(), timeout=0.05)
                    except asyncio.TimeoutError:
                        continue
                    if item is None:
                        break
                    if cancel_local.is_set():
                        break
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
                if cancel_local.is_set():
                    try:
                        await asyncio.wait_for(generacion, timeout=0.25)
                    except (asyncio.TimeoutError, Exception):
                        pass
                else:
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
                    # No interrumpir la IA solo por detección de ruido/VAD (SpeechStarted):
                    # la interrupción únicamente ocurre cuando se escucha una palabra clave.
                    if self.esperando_cliente:
                        self._cancelar_ack_silencio()
                    if not self.esta_ia_activa() and not self.hablando:
                        self.hablando = True
                        print(f"🎙️  [{self.stream_id}] cliente empieza a hablar")

                elif tipo == "Results":
                    alternativas = data.get("channel", {}).get("alternatives") or [{}]
                    alternativa = alternativas[0] if isinstance(alternativas[0], dict) else {}
                    texto = (alternativa.get("transcript") or "").strip()

                    if texto and self.esperando_cliente:
                        self._cancelar_ack_silencio()

                    ia_activa = self.esta_ia_activa()
                    kw = _detectar_palabra_clave_interrupcion(texto) if texto else None

                    if ia_activa and not self.interrupcion_autorizada:
                        if kw:
                            self.interrupcion_autorizada = True
                            self.esperando_cliente = False
                            self.hablando = True
                            await self.interrumpir_ia(f"palabra clave '{kw}'")
                        else:
                            if data.get("is_final") and texto:
                                print(
                                    f"🔇 [{self.stream_id}] Ruido/audio ignorado mientras la IA habla: {texto!r}"
                                )
                            continue
                    elif (
                        not ia_activa
                        and not self.interrupcion_autorizada
                        and kw
                        and (time.monotonic() - self.ultimo_audio_enviado) < 3.0
                    ):
                        # Si Telnyx aún tuviera audio residual en cola de red, forzamos clear
                        self.interrupcion_autorizada = True
                        await self.interrumpir_ia(f"palabra clave '{kw}'")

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
                    if self.esta_ia_activa() and not self.interrupcion_autorizada:
                        continue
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
            self.interrupcion_autorizada = False
            return
        texto = " ".join(self.parciales).strip()
        self.parciales = []
        self.ultimo_interino = ""
        if not texto:
            self.interrupcion_autorizada = False
            return
        vino_de_interrupcion = self.interrupcion_autorizada
        if self.esta_ia_activa() and not vino_de_interrupcion:
            kw = _detectar_palabra_clave_interrupcion(texto)
            if not kw:
                print(f"🔇 [{self.stream_id}] Turno sin palabra clave ignorado mientras la IA habla: {texto!r}")
                return
            vino_de_interrupcion = True
            self.cancel_event.set()
            self.marcas_pendientes.clear()
            self.bot_hablando_hasta = 0.0
        self.interrupcion_autorizada = False

        # Si el cliente solo dijo una palabra de pausa/atención ('detente', 'oye', 'espera',
        # 'stop', 'hold on'), nos quedamos callados escuchando su solicitud real en vez de
        # hablarle encima de inmediato.
        if vino_de_interrupcion and _es_solo_interrupcion(texto):
            idioma_pausa = _detectar_idioma_heuristico(texto, self.idioma_actual)
            self.idioma_actual = idioma_pausa
            self.esperando_cliente = True
            self._cancelar_ack_silencio()
            self._ack_silencio_task = self._lanzar_tarea(
                self._confirmar_escucha_si_silencio(idioma_pausa)
            )
            print(f"👂 [{self.stream_id}] IA pausada tras '{texto}' — escuchando al cliente...")
            return

        self.esperando_cliente = False
        self._cancelar_ack_silencio()
        print(f"🗣️  [{self.stream_id}] {texto}")
        self._lanzar_tarea(self.responder_y_hablar(texto))

    async def cerrar(self):
        self.cancel_event.set()
        self._cancelar_ack_silencio()
        self.marcas_pendientes.clear()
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

            elif event == "mark":
                marca = (data.get("mark") or {}).get("name")
                if stream_id in transcriptores:
                    transcriptores[stream_id].registrar_mark_completado(marca)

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
