# Asissta — Sistema Inteligente de Toma de Pedidos por Voz y Gestión Web (`v1.0`)

**Asissta** es un sistema integral para restaurantes y negocios de comida que atiende llamadas telefónicas en tiempo real mediante **IA de voz bilingüe (Español / Inglés)** y centraliza toda la operación diaria en un **Panel Web responsivo** para Colaboradores y Administradores.

- **Repositorio GitHub (`v1.0`):** https://github.com/Carlos8500/Proyecto-Asissta-Definitive
- **Video demo de respaldo:** [Ver video en OneDrive / SharePoint](https://cancunit-my.sharepoint.com/:v:/g/personal/l22530356_cancun_tecnm_mx/IQDo9SY-l8BzRZCoxGUBK6OkAZ7nxfwxXqC-hF-KEmIGySM?e=eqpuVS&nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJTdHJlYW1XZWJBcHAiLCJyZWZlcnJhbFZpZXciOiJTaGFyZURpYWxvZy1MaW5rIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXcifX0%3D)
- **Tablero Trello:** https://trello.com/invite/b/6ae4b252874653f80c1b999a/ATTIecd44982f74f1a751204a717d861970b03870F8D/assistasistema-de-llamadas-para-pedidos-con-ia

Ver [ARQUITECTURA.md](ARQUITECTURA.md) para diagramas detallados de flujo/seguridad y [MEJORAS.md](MEJORAS.md) para el historial de optimización de latencia.

---

## ¿Qué hace el sistema?

### Funcionalidades implementadas (`v1.0`)
1. **Atención telefónica automatizada por IA (`bot_restaurante.py` + `ws_voicecall.py` + `llm_consulting_sql.py`):**
   - Contesta llamadas reales vía **Telnyx Call Control V2** e inicia audio bidireccional RTP (`mulaw 8 kHz`).
   - Transcripción y síntesis de voz en streaming con **Deepgram** (`nova-3`/`nova-2` STT multilingüe + voces **Aura-2** en español e inglés).
   - Soporte de **hasta 5+ llamadas simultáneas**, **interrupción por palabras clave (ES/EN)** con filtro anti-ruido (`clear`/`mark` en Telnyx), precios hablados exclusivamente en **Pesos Mexicanos (MXN)** en ambos idiomas, memoria por llamada, identificación por número telefónico y **segunda llamada** para modificar o cancelar pedidos existentes.
   - **Firewall SQL + anti-prompt-injection:** lista blanca de tablas/operaciones (`productos`, `categorias`, `clientes`, `pedidos`, `detalle_pedido`, `envios_domicilio`), bloqueo de comandos destructivos o acceso a cuentas/caja, y sanitizador de salida de voz.
2. **Panel Operativo — Pedidos (`/empleado`, vista inicial para ambos roles):**
   - Visualización en tiempo real de pedidos entrantes y manuales con tarjetas por estado (`PENDIENTE`, `TOMADO`, `TERMINADO`, `CANCELADO`), botones alineados en una sola fila (**Tomado**, **Terminado**, **Editar**, **Eliminar**), modalidad (`Comer aquí`, `Para llevar`, `Domicilio`) y creación/edición manual.
   - Filtros dinámicos configurables por el Administrador, consulta **Ver Menú** (solo lectura), **Mi Perfil** para Colaboradores (6 avatares, encuadre y botón **Restablecer**) y **UX/UI dedicada para celulares y tablets** sin alterar la vista de escritorio.
   - **Alertas sonoras configurables** vía Web Audio API cuando entra un pedido nuevo (6 tonos sintetizados, volumen `0–100%` y duración `1–120 s`).
3. **Panel Administrativo — Administrador (`/dueno`):**
   - **Gestión del Menú:** catálogo con buscador y modales para agregar, editar y eliminar productos y categorías.
   - **Filtros de Pedidos:** activar/desactivar filtros visibles para el equipo operativo.
   - **Colaboradores:** alta modal con verificación por correo real de Google (**Gmail SMTP**) y baja de personal.
   - **Corte de Caja:** arqueo del turno con desglose Restaurante/Domicilio, diferencia de efectivo y cierre histórico.
   - **Historial de Ventas:** filtros por rango de fechas, tipo y estado, KPIs, productos más vendidos y detalle con scroll propio.
   - **Notificaciones Sonoras:** interruptor global, selector de 6 tonos con prueba previa, volumen y duración exacta por teclado (`1–120 s`).
   - **Mi Perfil:** 6 avatares optimizados o subida de imagen con encuadre (X, Y, Zoom), botón **Restablecer**, edición de nombre/contraseña y **Eliminar cuenta de Administrador** en modal de 2 pasos (contraseña + código enviado a Gmail).
4. **Acceso Persuasivo, Landing Page y Accesibilidad Global:**
   - Ventanas de **Login y Registro** rediseñadas con **recuperación de contraseña en 2 pasos vía correo de Google (Gmail SMTP)** y script `asistente-voz/probar_correo.py`.
   - **Landing Page comercial** independiente (`Landing_Page_Asissta/`, Node.js + Express + React SSR en puerto `3000`) con video demo en reproducción automática continua, 4 pestañas interactivas y cabeceras `CSP` / `X-Frame-Options: DENY`.
   - 5 temas de color (*Azul Asissta*, *Modo Oscuro*, *Terracota Gourmet*, *Esmeralda Fresco*, *Amatista Moderno*) y accesibilidad WCAG.
5. **Seguridad:**
   - Autenticación por roles (`ADMINISTRADOR`, `COLABORADOR`), hashing `scrypt`, rate limiting en rutas Auth/eliminación, comparación en tiempo constante (`hmac.compare_digest`), sanitización de errores HTTP 500 (sin filtrar trazas SQL), tokens opcionales para `/webhook` y `/ws`, validación de imágenes y PostgreSQL enlazado a `127.0.0.1:5432`.

### Qué quedó pendiente (Backlog futuro)
- Despliegue permanente en servidor cloud con dominio fijo y certificados TLS gestionados (actualmente se expone con Dev Tunnels / ngrok para pruebas).
- Integración de pagos en línea o terminal punto de venta (TPV) para cobro automatizado en entregas a domicilio.
- Soporte multi-sucursal (tenant por restaurante) y panel de métricas de latencia por llamada en vivo.
- Pruebas piloto en operación real dentro de un restaurante para medir tiempo promedio de atención y precisión en horario pico.

---

## Stack Tecnológico

| Capa | Tecnologías |
|---|---|
| **Backend Web y Webhook** | Python 3.11+, Flask 3.1.3, Werkzeug Security |
| **Servidor de Voz en Vivo** | FastAPI 0.138, Uvicorn, WebSockets 16.0 |
| **Telefonía y Audio IA** | Telnyx Call Control API V2 (RTP bidireccional), Deepgram STT (`nova-3`/`nova-2`) & TTS (`aura-2`) |
| **Motor LLM (Tool-Calling SQL)** | API OpenAI-compatible (OpenAI, Anthropic Claude, Groq u Ollama local) |
| **Base de Datos** | PostgreSQL 17 en Docker (`Docker/init/schema.sql` y `seed.sql`) |
| **Frontend Panel Web** | HTML5, Tailwind CSS, JavaScript modular (`asissta-prefs.js`, `asissta-sound.js`), CSS Variables (`asissta-ui.css`), Web Audio API |
| **Landing Page Comercial** | Node.js, Express 5, React 19 SSR (`renderToStaticMarkup`), CSS moderno (`Landing_Page_Asissta/`) |

---

## Instalación y Ejecución Paso a Paso

### Requisitos previos
- Python 3.11 o superior
- Docker Desktop activo
- Herramienta de túnel público (VS Code Dev Tunnels o `ngrok`) solo si recibirás llamadas reales de Telnyx

### 1. Configurar variables de entorno
Copia `.env.example` a `.env` en la raíz del proyecto y completa tus claves locales:

```powershell
Copy-Item .env.example .env
```

> Para pruebas locales **sin servidor de correo SMTP**, establece `ASISSTA_DEV_MODE=true` en `.env` para ver códigos de verificación en pantalla. Para generar `FLASK_SECRET_KEY`, `TELNYX_WEBHOOK_TOKEN` o `WS_STREAM_TOKEN`:
> ```powershell
> python -c "import secrets; print(secrets.token_hex(32))"
> ```

### 2. Levantar PostgreSQL en Docker
```powershell
docker compose -f Docker/docker-compose.yml up -d
```
Esto levanta `restaurante-postgres` en `127.0.0.1:5432`, crea las **10 tablas** (`Docker/init/schema.sql`) y carga automáticamente los usuarios y datos de prueba (`Docker/init/seed.sql`).

### 3. Instalar dependencias (si recreas el entorno virtual)
```powershell
python -m venv asistente-voz
.\asistente-voz\Scripts\Activate.ps1
pip install -r asistente-voz/requirements.txt
```

### 4. Iniciar los servicios
**Opción rápida en Windows:**
```powershell
.\iniciar_bot.ps1
```

**Opción manual (en dos terminales):**
- **Terminal 1 — Panel Web y Webhook Telnyx (`:5000`):**
  ```powershell
  cd asistente-voz
  ..\asistente-voz\Scripts\python.exe bot_restaurante.py
  ```
- **Terminal 2 — Servidor WebSocket de Audio (`:8000`):**
  ```powershell
  cd asistente-voz
  ..\asistente-voz\Scripts\uvicorn.exe ws_voicecall:app --reload --port 8000
  ```
- **Terminal 3 — Landing Page Comercial (`:3000`):**
  ```powershell
  cd Landing_Page_Asissta
  npm install
  npm start
  ```

### 5. Exponer puertos (para llamadas reales de Telnyx)
Con VS Code Dev Tunnels o `ngrok`:
- Expón el puerto **5000** público y pega `https://<tu-url-5000>/webhook` (o `/webhook?token=<TELNYX_WEBHOOK_TOKEN>`) en tu Call Control App V2 de Telnyx.
- Expón el puerto **8000** público y coloca `TELNYX_STREAM_URL=wss://<tu-url-8000>/ws` en `.env`.

---

## Usuarios y Datos de Prueba (`Docker/init/seed.sql`)

Al inicializar PostgreSQL desde Docker por primera vez, quedan listas las siguientes **cuentas locales de prueba**:

| Rol | Correo | Contraseña | Acceso al iniciar sesión |
|---|---|---|---|
| **Administrador** | `admin@asissta.demo` | `AsisstaAdmin2026!` | Inicia en Pedidos (`/empleado`) con acceso total a `/dueno` (Gestión del Menú, Filtros, Colaboradores, Corte de Caja, Historial de Ventas, Notificaciones, Mi Perfil + Eliminar cuenta) |
| **Colaborador** | `colaborador@asissta.demo` | `AsisstaColab2026!` | Inicia en Pedidos (`/empleado`), consulta de Menú y Mi Perfil (sin eliminar cuenta) |

Además, se precargan **6 categorías**, **11 productos**, **4 clientes**, **5 pedidos** (en estados `PENDIENTE`, `TOMADO` y `TERMINADO`, tanto en restaurante como a domicilio) y **1 corte de caja histórico**.

---

## Equipo y Roles Scrum

- **Product Owner:** David Jesús Hernández Pech
- **Scrum Master:** Marco Majay Mosqueda
- **Developers:** Carlos Manuel Ortiz Mejía, Jorge Armando Hernández Cohuo
