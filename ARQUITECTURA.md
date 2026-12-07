# Arquitectura del Sistema — Asissta (`v1.0`)

Descripción de la arquitectura completa del sistema **Asissta**: asistente telefónico bilingüe con IA de voz (Telnyx + Deepgram + LLM SQL) integrado en tiempo real con el panel web operativo/administrativo (Flask + PostgreSQL).

> Los diagramas usan Mermaid y se visualizan directamente en GitHub o en la vista previa de Markdown de VS Code (`Ctrl+Shift+V`).

---

## Diagrama de arquitectura general

```mermaid
flowchart LR
    cliente(["📞 Cliente<br/>(Teléfono ES / EN)"])
    personal(["👤 Colaborador / Administrador<br/>(Navegador Web / Móvil)"])

    subgraph telnyx["Telnyx Call Control V2 (Nube)"]
        speak["Media Streaming RTP Bidireccional<br/>mulaw 8 kHz (pcmu)"]
    end

    subgraph flask["bot_restaurante.py + panel_web.py — Flask :5000"]
        webhook["/webhook<br/>• Token TELNYX_WEBHOOK_TOKEN<br/>• Contesta e inicia streaming"]
        panel["Panel Web + API REST<br/>• Auth por roles, rate limit<br/>• Pedidos, Menú, Caja, Ventas<br/>• Alertas sonoras, Temas/A11y"]
    end

    subgraph ws["ws_voicecall.py — FastAPI :8000 (/ws)"]
        stt["TranscriptorDeepgram<br/>STT streaming (nova-3 / nova-2)<br/>language=multi + barge-in"]
        tts["_tts_deepgram_streaming()<br/>TTS Aura-2 ES/EN + Filtro salida"]
    end

    subgraph llm["llm_consulting_sql.py"]
        agente["LLM Tool-Calling<br/>OpenAI / Claude / Groq / Ollama<br/>Firewall SQL (lista blanca)"]
    end

    db[("PostgreSQL 17 — Docker (127.0.0.1:5432)<br/>10 tablas: usuarios, clientes, categorias,<br/>productos, pedidos, detalle_pedido,<br/>envios_domicilio, cortes_caja,<br/>configuracion_filtros, configuracion_notificaciones")]
    deepgram["API Deepgram<br/>STT WS + /v1/speak HTTP streaming"]

    cliente <-->|"Voz en vivo"| speak
    speak -->|"call.initiated / answered / hangup"| webhook
    webhook -->|"streaming_start (wss + WS_STREAM_TOKEN)"| speak
    speak -->|"Audio inbound mulaw"| stt
    stt <-->|"Streaming STT"| deepgram
    stt -->|"Transcripción + historial + contexto cliente"| agente
    agente <-->|"validar_sql_seguro()"| db
    agente -->|"Oraciones [ES]/[EN]"| tts
    tts <-->|"HTTP streaming mulaw"| deepgram
    tts -->|"Audio outbound base64 + clear (barge-in)"| speak
    personal <-->|"HTTPS / Polling 5s + Web Audio API"| panel
    panel <-->|"Consultas y transacciones SQL"| db
```

---

## Componentes principales

| Archivo | Rol | Función principal |
|---|---|---|
| `bot_restaurante.py` | Servidor Flask (`:5000`) | Expone `/webhook`, valida `TELNYX_WEBHOOK_TOKEN`, contesta llamadas, inicia streaming RTP con `WS_STREAM_TOKEN` e integra el Blueprint `panel_bp` con cabeceras y cookies seguras. |
| `panel_web.py` | API REST y vistas HTML | Autenticación con `scrypt` (`ADMINISTRADOR` / `COLABORADOR`), rate limiting, verificación de correo, CRUD de pedidos/productos/categorías, gestión de colaboradores, corte de caja, historial de ventas, configuración de alertas sonoras, preferencias de 5 temas y accesibilidad. |
| `ws_voicecall.py` | Servidor FastAPI (`:8000`) | Atiende WebSocket `/ws` (con token `WS_STREAM_TOKEN`), conecta con Deepgram STT (`nova-3`/`nova-2`, `multi`), implementa **barge-in real** (`clear`), detecta idioma `[ES]`/`[EN]`, sanitiza salidas TTS y soporta 5+ llamadas simultáneas. |
| `llm_consulting_sql.py` | Agente IA y Firewall SQL | `responder_pregunta_streaming()` con memoria de llamada (hasta 40 mensajes), precarga de contexto por teléfono (`obtener_contexto_llamada`) y `validar_sql_seguro()` con lista blanca de tablas y bloqueo de sentencias administrativas/destructivas. |
| `Docker/init/schema.sql` & `seed.sql` | Base de datos PostgreSQL 17 | Define las 10 tablas relacionales y carga usuarios de prueba, menú inicial, pedidos y corte de demostración. |
| `templates/` & `static/` | Interfaz Web Responsiva | Plantillas `login.html`, `registro.html`, `recuperar.html`, `empleado.html`, `dueno.html` más `asissta-ui.css`, `asissta-prefs.js` y `asissta-sound.js`. |

---

## Seguridad implementada (`v1.0`)

- **Firewall SQL por lista blanca:** la IA de voz solo puede leer/operar sobre tablas de operación (`productos`, `categorias`, `clientes`, `pedidos`, `detalle_pedido`, `envios_domicilio`) y nunca sobre `usuarios` o `cortes_caja`, ni ejecutar `DROP`/`TRUNCATE`/`ALTER` o consultas sin `WHERE`.
- **Sanitización de salida TTS:** intercepta cualquier fuga accidental de SQL, variables de entorno o patrones de API keys antes de sintetizar voz.
- **Protección de endpoints externos:** validación por token en `/webhook` (`TELNYX_WEBHOOK_TOKEN`) y `/ws` (`WS_STREAM_TOKEN`).
- **Panel Web endurecido:** rate limiting en autenticación, `ASISSTA_DEV_MODE=false` por defecto, validación anti-XSS en imágenes de perfil y PostgreSQL enlazado a `127.0.0.1:5432`.

Ver [MEJORAS.md](MEJORAS.md) para el detalle histórico de optimizaciones de latencia.
