# ============================================================
#  Bot de Restaurante — Telnyx
#  Contesta llamadas y dice "Bienvenido al restaurante"
# ============================================================
#
#  INSTALACION (una sola vez en tu terminal):
#  pip install flask requests
#
#  COMO CORRERLO:
#  python bot_restaurante.py
#
#  Luego en otra terminal abre el tunel con ngrok:
#  ngrok http 5000
#
#  Copia la URL https://xxxx.ngrok.io/webhook (o Dev Tunnel) que te da el tunel
#  y ponla en tu Call Control App de Telnyx (API V2) como webhook URL.
#  La URL wss:// del puerto 8000 va en TELNYX_STREAM_URL dentro de .env.
# ============================================================

import hmac
import os
import secrets
import threading
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from flask import Flask, request, Response
import requests
from requests.adapters import HTTPAdapter

from panel_web import panel_bp

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

app = Flask(__name__)
_env_secret = (os.environ.get("FLASK_SECRET_KEY") or "").strip()
app.secret_key = _env_secret if _env_secret else secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("FLASK_COOKIE_SECURE", "false").strip().lower() == "true"
)
app.register_blueprint(panel_bp)


@app.after_request
def _agregar_cabeceras_seguridad(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


# ── API Key, tokens y URL de streaming de Telnyx, cargadas desde .env ─
# La API Key la encuentras en: portal.telnyx.com → Auth → API Keys
TELNYX_API_KEY = os.environ.get("TELNYX_API_KEY", "").strip()
TELNYX_STREAM_URL = os.environ.get("TELNYX_STREAM_URL", "").strip()
TELNYX_WEBHOOK_TOKEN = os.environ.get("TELNYX_WEBHOOK_TOKEN", "").strip()
WS_STREAM_TOKEN = os.environ.get("WS_STREAM_TOKEN", "").strip()
_llamadas_origen = {}
_llamadas_lock = threading.Lock()

# Sesión HTTP con pool de conexiones para contestar 5+ llamadas simultáneas sin demora
_telnyx_session = requests.Session()
_telnyx_session.mount("https://", HTTPAdapter(pool_connections=10, pool_maxsize=20))

# ── Nota sobre el TTS ───────────────────────────────────────
# El bot ya no usa el /actions/speak de Telnyx (que cobra por caracter).
# Ahora la voz se genera con Deepgram y se inyecta a la llamada por el
# websocket de media streaming: ver hablar() en ws_voicecall.py.
# El mensaje de bienvenida tambien vive alla (MENSAJE_BIENVENIDA).


# ============================================================
#  Ruta principal: Telnyx llama aqui cuando llega una llamada
# ============================================================
@app.route("/webhook", methods=["POST"])
def webhook():
    expected_token = (os.environ.get("TELNYX_WEBHOOK_TOKEN") or TELNYX_WEBHOOK_TOKEN).strip()
    if expected_token:
        provided = (
            request.args.get("token")
            or request.headers.get("X-Webhook-Token")
            or ""
        ).strip()
        if not provided or not hmac.compare_digest(provided, expected_token):
            return Response(status=403)

    data = request.get_json(silent=True) or {}
    event_data = data.get("data") if isinstance(data, dict) else None
    if not isinstance(event_data, dict):
        return Response(status=400)

    # Obtenemos el tipo de evento
    event_type = event_data.get("event_type") or ""
    payload = event_data.get("payload") or {}
    if not isinstance(payload, dict):
        payload = {}

    print(f"\n📞 Evento recibido: {event_type}")
    print(f"   Estado: {payload.get('state', '?')}")

    # ── Cuando llega una llamada nueva ─────────────────────
    if event_type == "call.initiated":
        call_control_id = payload.get("call_control_id")
        if call_control_id:
            if payload.get("from"):
                with _llamadas_lock:
                    _llamadas_origen[call_control_id] = payload["from"]
            print(f"   ID de llamada: {call_control_id}")

            # Paso 1: contestar la llamada
            contestar(call_control_id)

    # ── Cuando la llamada ya fue contestada ────────────────
    elif event_type == "call.answered":
        call_control_id = payload.get("call_control_id")
        if call_control_id:
            with _llamadas_lock:
                caller_from = payload.get("from") or _llamadas_origen.pop(call_control_id, None)
            # iniciar_grabacion(call_control_id)

            print("   Llamada contestada — iniciando streaming...")

            # Paso 2: iniciar el media streaming bidireccional. La bienvenida
            # la dice el servidor websocket (ws_voicecall.py) usando Deepgram.
            iniciar_streaming(call_control_id, caller_from)

    elif event_type == "call.hangup":
        call_control_id = payload.get("call_control_id")
        if call_control_id:
            with _llamadas_lock:
                _llamadas_origen.pop(call_control_id, None)

    # Evento de grabación
    elif event_type in ["call.recording.saved"]:
        print("🎙 Grabación disponible (detalles omitidos en consola por seguridad)")

    # Telnyx espera siempre una respuesta 200 OK
    return Response(status=200)


# ============================================================
#  Funcion para contestar la llamada
# ============================================================
def contestar(call_control_id):
    if not TELNYX_API_KEY:
        print("   ⚠️  TELNYX_API_KEY no configurada; no se puede contestar la llamada.")
        return
    url = f"https://api.telnyx.com/v2/calls/{call_control_id}/actions/answer"
    headers = {
        "Authorization": f"Bearer {TELNYX_API_KEY}",
        "Content-Type": "application/json"
    }
    try:
        respuesta = _telnyx_session.post(url, headers=headers, json={}, timeout=10)
        print(f"   Contestar → status {respuesta.status_code}")
    except requests.RequestException as e:
        print(f"   ⚠️  Error al contestar llamada en Telnyx: {e}")


# ============================================================
#  Evento para iniciar la grabación de la llamada
# ============================================================
def iniciar_grabacion(call_control_id):
    if not TELNYX_API_KEY:
        return
    url = f"https://api.telnyx.com/v2/calls/{call_control_id}/actions/record_start"

    headers = {
        "Authorization": f"Bearer {TELNYX_API_KEY}",
        "Content-Type": "application/json"
    }

    body = {
        "format": "wav",
        "channels": "dual"
    }

    try:
        response = _telnyx_session.post(
            url,
            headers=headers,
            json=body,
            timeout=10,
        )
        print(f"Grabación iniciada → {response.status_code}")
    except requests.RequestException as e:
        print(f"   ⚠️  Error al iniciar grabación: {e}")

def iniciar_streaming(call_control_id, caller_from=None):
    if not TELNYX_API_KEY or not TELNYX_STREAM_URL:
        print("   ⚠️  TELNYX_API_KEY o TELNYX_STREAM_URL no configurada en .env; no se puede iniciar streaming.")
        return

    url = f"https://api.telnyx.com/v2/calls/{call_control_id}/actions/streaming_start"

    headers = {
        "Authorization": f"Bearer {TELNYX_API_KEY}",
        "Content-Type": "application/json"
    }

    stream_url = TELNYX_STREAM_URL
    qs_params = {}
    if caller_from:
        qs_params["from"] = caller_from
    ws_token = (os.environ.get("WS_STREAM_TOKEN") or WS_STREAM_TOKEN).strip()
    if ws_token:
        qs_params["token"] = ws_token
    if qs_params:
        sep = "&" if "?" in stream_url else "?"
        stream_url = f"{stream_url}{sep}{urlencode(qs_params)}"

    body = {
        "stream_url": stream_url,
        "stream_track": "both_tracks",
        # Modo bidireccional: permite mandarle audio a Telnyx por el mismo
        # websocket (asi inyectamos el TTS de Deepgram a la llamada).
        "stream_bidirectional_mode": "rtp",
        "stream_bidirectional_codec": "PCMU"
    }

    try:
        response = _telnyx_session.post(
            url,
            headers=headers,
            json=body,
            timeout=10,
        )
        print(f"Streaming → {response.status_code}")
    except requests.RequestException as e:
        print(f"   ⚠️  Error al iniciar streaming en Telnyx: {e}")

# ============================================================
#  Iniciar el servidor
# ============================================================
if __name__ == "__main__":
    flask_debug = os.environ.get("FLASK_DEBUG", "false").strip().lower() == "true"
    print("=" * 50)
    print("  Bot de Restaurante iniciado en puerto 5000")
    print("  Panel Web (Login/Admin/Colaborador): http://localhost:5000")
    print("  Webhook URL Telnyx:                  http://localhost:5000/webhook")
    print("=" * 50)
    app.run(host="0.0.0.0", port=5000, debug=flask_debug, threaded=True)