# Asistente de Voz — Bot de Restaurante (Telnyx)

Bot que contesta llamadas telefónicas vía Telnyx, transcribe el audio en
vivo con Deepgram (STT en streaming), responde preguntas sobre
mesas/productos/pedidos consultando una base de datos PostgreSQL a través
de un LLM con tool-calling (Groq o un modelo local), y contesta con voz
generada por Deepgram (TTS en streaming) inyectada a la llamada.

Ver [ARQUITECTURA.md](ARQUITECTURA.md) para el diagrama del flujo y
[MEJORAS.md](MEJORAS.md) para el historial de optimizaciones.

## Requisitos

- Python 3.11
- Docker (para levantar PostgreSQL)
- Una herramienta de túnel/forwarding (ngrok, VS Code Dev Tunnels, etc.)
  para exponer los puertos `5000` y `8000` a internet

> Ya **no** se necesita GPU ni CUDA: Whisper fue reemplazado por el STT en
> streaming de Deepgram. Si quieres correr el LLM en local (Ollama, etc.),
> la GPU queda libre para eso.

## 1. Variables de entorno

Copia `.env.example` a `.env` y completa tus credenciales reales
(usuario/password de Postgres, API keys de Telnyx, Groq y Deepgram):

```
cp .env.example .env
```

## 2. Levantar la base de datos

```
cd Docker
docker compose up -d
```

Esto crea el contenedor de PostgreSQL (`restaurante-postgres`) en el
puerto `5432` y ejecuta `Docker/init/schema.sql` y `Docker/init/seed.sql`
para crear las tablas (`usuarios`, `clientes`, `productos`, `pedidos`,
`envios_domicilio`, `detalle_pedido`) y cargar datos
de ejemplo.

## 3. Activar el entorno virtual

La carpeta `asistente-voz/` es el propio entorno virtual de Python (y
también contiene el código fuente del bot).

PowerShell:
```
.\asistente-voz\Scripts\Activate.ps1
```

CMD:
```
asistente-voz\Scripts\activate.bat
```

## 4. Instalar dependencias

Con el venv activado:

```
pip install -r asistente-voz/requirements.txt
```

## 5. Ejecutar los dos servicios

Necesitas **dos terminales** (ambas con el venv activado), una para cada
script, parados dentro de `asistente-voz/`:

**Terminal 1 — `bot_restaurante.py`** (Flask, puerto `5000`, recibe los
webhooks de Telnyx y contesta la llamada):

```
cd asistente-voz
python bot_restaurante.py
```

**Terminal 2 — `ws_voicecall.py`** (FastAPI/WebSocket, puerto `8000`,
recibe el audio en vivo de la llamada y hace la transcripción + respuesta):

```
cd asistente-voz
uvicorn ws_voicecall:app --reload --port 8000
```

> `ws_voicecall.py` importa `llm_consulting_sql.py`, que se conecta a
> Postgres apenas se importa el módulo — asegúrate de que el contenedor
> del paso 2 ya esté corriendo antes de levantar este servicio.

> **Atajo en Windows:** también puedes ejecutar `.\iniciar_bot.ps1` desde la raíz para verificar Docker/Ollama y abrir ambos servicios automáticamente en dos terminales.

## ⚠️ Nota importante: forwarding de puertos 5000 y 8000

Telnyx necesita llegar a tu máquina desde internet, así que **ambos
puertos deben quedar expuestos públicamente** mientras el bot esté en uso:

- **Puerto 5000** → webhook de Telnyx (`call.initiated`, `call.answered`, etc.)
- **Puerto 8000** → streaming de audio de la llamada (`/ws`)

Con ngrok, por ejemplo, necesitarías dos túneles simultáneos:

```
ngrok http 5000
ngrok http 8000
```

Después de levantar los túneles:

1. Copia la URL pública del puerto `5000` (`https://xxxx.ngrok.io/webhook` o
   tu Dev Tunnel terminado en `/webhook`) y pégala como webhook URL en tu
   **Call Control App** (API V2) del portal de Telnyx.
2. Copia la URL pública del puerto `8000` en su variante `wss://`
   (websocket, terminada en `/ws`) y colócala en `TELNYX_STREAM_URL` dentro
   de tu `.env`.

Si usas VS Code Dev Tunnels en vez de ngrok, el mismo principio aplica:
ambos puertos (5000 y 8000) deben tener su forwarding activo y ser
visibles (`Public`) para que Telnyx pueda alcanzarlos.
