import hmac
import html
import json
import math
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from functools import wraps
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from flask import (
    Blueprint,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

panel_bp = Blueprint("panel", __name__, template_folder="templates")

_tls_conn = threading.local()
_schema_initialized = False
_schema_lock = threading.Lock()
_rate_limit_store: dict[str, list[float]] = {}
_rate_limit_lock = threading.Lock()


def _es_modo_dev() -> bool:
    """Devuelve True solo si ASISSTA_DEV_MODE=true está habilitado explícitamente.
    Evita filtrar códigos de verificación o recuperación por HTTP en producción."""
    return os.environ.get("ASISSTA_DEV_MODE", "false").strip().lower() == "true"


def _error_interno(mensaje_usuario: str, exc: Exception):
    """Registra el detalle técnico en el servidor y devuelve un mensaje genérico seguro al cliente."""
    print(f"[ERROR INTERNO] {mensaje_usuario}: {exc}", flush=True)
    return jsonify({"error": f"{mensaje_usuario}. Intenta nuevamente."}), 500


def _verificar_rate_limit(clave: str, max_intentos: int = 15, ventana_seg: int = 300) -> bool:
    """Límite en memoria contra fuerza bruta en rutas de autenticación.
    Devuelve True si la petición está permitida, False si excedió el límite."""
    ahora = time.monotonic()
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "local").split(",")[0].strip()
    bucket_key = f"{clave}:{ip}"
    with _rate_limit_lock:
        intentos = [t for t in _rate_limit_store.get(bucket_key, []) if ahora - t < ventana_seg]
        if len(intentos) >= max_intentos:
            _rate_limit_store[bucket_key] = intentos
            return False
        intentos.append(ahora)
        _rate_limit_store[bucket_key] = intentos
        return True


_RE_LOGO_AVATAR_LOCAL = re.compile(r"^/static/avatars/avatar-[a-z0-9_-]+\.(?:jpg|jpeg|png|webp)$", re.I)
_RE_LOGO_DATA_URI = re.compile(r"^data:image/(?:png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=\s]+$", re.I)


def _validar_logo_url(url: str) -> bool:
    """Solo permite vacío, avatares locales permitidos o data URI de imagen raster segura (sin SVG/JS)."""
    if not url:
        return True
    return bool(_RE_LOGO_AVATAR_LOCAL.match(url) or _RE_LOGO_DATA_URI.match(url))


def _generar_codigo_6() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


def _leer_config_smtp() -> tuple[str, int, str, str, str]:
    """Lee y normaliza la configuración SMTP desde variables de entorno."""
    host = (os.environ.get("SMTP_HOST") or "").strip().strip('"').strip("'")
    user = (os.environ.get("SMTP_USER") or "").strip().strip('"').strip("'")
    password = (os.environ.get("SMTP_PASSWORD") or "").strip().strip('"').strip("'")
    if host.lower() == "smtp.gmail.com" and " " in password:
        # Google muestra las Contraseñas de aplicación separadas en 4 bloques con espacios.
        password = password.replace(" ", "")
    raw_port = (os.environ.get("SMTP_PORT") or "587").strip().strip('"').strip("'")
    try:
        port = int(raw_port)
    except ValueError:
        port = 587
    remitente = (os.environ.get("SMTP_FROM") or user or "no-reply@asissta.local").strip().strip('"').strip("'")
    return host, port, user, password, remitente


def _smtp_configurado() -> bool:
    host, _, user, password, _ = _leer_config_smtp()
    return bool(host and user and password)


def _enviar_correo(
    destinatario: str,
    asunto: str,
    cuerpo: str,
    codigo_resaltado: str | None = None,
) -> tuple[bool, str | None]:
    """Envía correo vía SMTP si SMTP_HOST/SMTP_USER/SMTP_PASSWORD están en .env.
    Si no hay SMTP configurado, imprime el contenido en consola y devuelve (False, None)."""
    host, port, user, password, remitente = _leer_config_smtp()

    if not host or not user or not password:
        print(f"\n[CORREO - MODO LOCAL SIN SMTP]\nPara: {destinatario}\nAsunto: {asunto}\n{cuerpo}\n")
        return False, None

    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = remitente if "<" in remitente else formataddr(("Asissta", remitente))
    msg["To"] = destinatario
    msg["Date"] = formatdate(localtime=True)
    dominio_id = remitente.split("@", 1)[1].rstrip(">") if "@" in remitente else "asissta.local"
    msg["Message-ID"] = make_msgid(domain=dominio_id)
    msg.set_content(cuerpo)

    parrafos_html = "".join(
        f"<p style='margin:0 0 12px 0;color:#1e293b;font-size:15px;line-height:1.5;'>{html.escape(linea)}</p>"
        for linea in cuerpo.splitlines()
        if linea.strip() and (not codigo_resaltado or linea.strip() != codigo_resaltado.strip())
    )
    bloque_codigo = ""
    if codigo_resaltado:
        bloque_codigo = (
            "<div style='margin:20px 0;padding:16px 20px;background:#eef2ff;border:1px solid #c7d2fe;"
            "border-radius:10px;text-align:center;'>"
            "<div style='font-size:12px;color:#475569;text-transform:uppercase;letter-spacing:1px;margin-bottom:6px;'>"
            "Código de verificación</div>"
            f"<div style='font-family:Consolas,Monaco,monospace;font-size:32px;font-weight:700;"
            f"letter-spacing:8px;color:#1d4ed8;'>{html.escape(codigo_resaltado)}</div>"
            "</div>"
        )
    cuerpo_html = (
        "<!doctype html><html lang='es'><body style='margin:0;padding:24px;background:#f8fafc;"
        "font-family:Segoe UI,Arial,sans-serif;'>"
        "<div style='max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;"
        "border-radius:14px;padding:28px;'>"
        f"<h2 style='margin:0 0 16px 0;color:#0f172a;font-size:19px;'>{html.escape(asunto)}</h2>"
        f"{parrafos_html}{bloque_codigo}"
        "<p style='margin:18px 0 0 0;font-size:12px;color:#64748b;'>"
        "Si no solicitaste este código, puedes ignorar este mensaje.</p>"
        "</div></body></html>"
    )
    msg.add_alternative(cuerpo_html, subtype="html")

    tls_ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=tls_ctx) as server:
                server.ehlo()
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls(context=tls_ctx)
                server.ehlo()
                server.login(user, password)
                server.send_message(msg)
        print(f"[CORREO SMTP] Enviado correctamente a {destinatario} vía {host}:{port}")
        return True, None
    except smtplib.SMTPAuthenticationError as e:
        print(
            f"[ERROR SMTP AUTH] Autenticación rechazada por {host}:{port} para {user}: {e}. "
            "Si usas Gmail, habilita la verificación en 2 pasos y usa una 'Contraseña de aplicación' de 16 caracteres."
        )
        return False, "Error de autenticación SMTP (verifica SMTP_USER y la contraseña de aplicación)."
    except Exception as e:
        print(f"[ERROR SMTP] No se pudo enviar correo a {destinatario} vía {host}:{port}: {e}")
        return False, str(e)


def _adjuntar_estado_envio_correo(resp: dict, enviado: bool, err_smtp: str | None, codigo: str) -> dict:
    """Completa la respuesta JSON con el estado real del envío de correo sin filtrar códigos en producción."""
    smtp_ok = _smtp_configurado()
    resp["email_sent"] = enviado
    resp["smtp_configured"] = smtp_ok
    if not enviado:
        if not smtp_ok:
            resp["email_warning"] = (
                "No se envió el correo porque SMTP no está configurado en .env "
                "(agrega SMTP_HOST, SMTP_USER y SMTP_PASSWORD, o activa ASISSTA_DEV_MODE=true para pruebas locales)."
            )
        else:
            resp["email_warning"] = (
                "No se pudo enviar el correo desde el servidor SMTP. "
                "Revisa las credenciales SMTP en .env (en Gmail usa una Contraseña de aplicación) y la consola del servidor."
            )
        if _es_modo_dev():
            resp["dev_mode"] = True
            resp["dev_code"] = codigo
            if err_smtp:
                resp["smtp_warning"] = err_smtp
    return resp


def _normalizar_modalidad_restaurante(tipo_entrega: str, valor: str | None) -> str | None:
    """Normaliza la subcategoría de restaurante a 'PARA_LLEVAR' o 'COMER_AQUI'."""
    if (tipo_entrega or "").strip().upper() != "RESTAURANTE":
        return None
    limpio = (valor or "").strip().upper().replace("Í", "I").replace("-", "_").replace(" ", "_")
    if limpio in ("PARA_LLEVAR", "LLEVAR", "RECOGER", "PARA_RECOGER"):
        return "PARA_LLEVAR"
    if limpio in ("COMER_AQUI", "AQUI", "LOCAL", "EN_RESTAURANTE", "COMER_EN_RESTAURANTE"):
        return "COMER_AQUI"
    # Pedidos antiguos de RESTAURANTE sin subcategoría corresponden a comer aquí
    return "COMER_AQUI"


def _normalizar_estado_pedido(estado: str | None) -> str:
    """Normaliza estados equivalentes para que coincidan con los filtros del panel."""
    est = (estado or "PENDIENTE").strip().upper()
    if est in ("CANCELADO", "CANCELADA", "ANULADO", "CANCELED", "CANCELLED"):
        return "CANCELADO"
    if est in ("TERMINADO", "COMPLETADO", "ENTREGADO", "FINALIZADO"):
        return "TERMINADO"
    if est in ("TOMADO", "ATENDIDO", "PREPARANDO", "LISTO"):
        return "TOMADO"
    return "PENDIENTE"

FILTROS_DEFAULT = {
    "todos": True,
    "pendiente": True,
    "tomado": True,
    "terminado": True,
    "cancelado": True,
    "restaurante": True,
    "domicilio": True,
    "restaurante_para_llevar": True,
    "restaurante_comer_aqui": True,
}

CATEGORIAS_DEFAULT = (
    "Pizzas",
    "Hamburguesas",
    "Entradas",
    "Bebidas",
    "Otro",
)

_DESCRIPCIONES_SEMILLA = {
    "Pizza Pepperoni": "Masa artesanal con salsa de tomate de la casa, queso mozzarella fundido y pepperoni crujiente.",
    "Pizza Hawaiana": "Salsa de tomate, queso mozzarella, jamón horneado y trozos de piña dulce.",
    "Pizza Margarita": "Salsa pomodoro, mozzarella fresca, rodajas de jitomate y hojas de albahaca.",
    "Pizza Cuatro Quesos": "Mezcla cremosa de mozzarella, parmesano, gorgonzola y queso gouda.",
    "Hamburguesa Clasica": "Carne de res 180g a la parrilla, queso cheddar, lechuga, jitomate y aderezo especial.",
    "Papas A La Francesa": "Papas corte clásico recién fritas con un toque de sal de mar y especias.",
    "Alitas Bbq": "Orden de alitas crujientes bañadas en salsa BBQ ahumada de la casa.",
    "Refresco Cola": "Refresco de cola bien frío de 355 ml.",
    "Agua Mineral": "Agua mineral natural con gas de 355 ml.",
    "Limonada Natural": "Jugo de limón recién exprimido con agua natural o mineral y toque de hierbabuena.",
}


def _get_conn():
    """Devuelve una conexión activa a PostgreSQL por hilo (thread-local)
    para evitar colisiones cuando múltiples empleados y llamadas operan a la vez."""
    global _schema_initialized
    conn = getattr(_tls_conn, "conn", None)
    if conn is None or conn.closed != 0:
        conn = psycopg2.connect(
            host=os.environ.get("POSTGRES_HOST", "localhost"),
            port=int(os.environ.get("POSTGRES_PORT", "5432")),
            database=os.environ["POSTGRES_DB"],
            user=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
        )
        conn.autocommit = True
        _tls_conn.conn = conn

    if not _schema_initialized:
        with _schema_lock:
            if not _schema_initialized:
                _asegurar_esquema(conn)
                _schema_initialized = True
    return conn


def _normalizar_rol(rol_raw) -> str:
    r = (rol_raw or "").strip().upper()
    if r in ("ADMINISTRADOR", "ADMIN", "DUENO", "DUEÑO"):
        return "ADMINISTRADOR"
    return "COLABORADOR"


def _es_admin(usuario) -> bool:
    return bool(usuario) and _normalizar_rol(usuario.get("rol")) == "ADMINISTRADOR"


def _asegurar_esquema(conn):
    """Crea la tabla `usuarios` y migra roles/columnas si aún no
    existen en un volumen de PostgreSQL creado previamente."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS usuarios (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(100) NOT NULL,
                correo VARCHAR(150) UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                rol VARCHAR(20) NOT NULL
                    CHECK (rol IN ('ADMINISTRADOR', 'COLABORADOR')),
                fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("""
            DO $$
            DECLARE
                cname text;
            BEGIN
                FOR cname IN
                    SELECT conname
                    FROM pg_constraint
                    WHERE conrelid = 'usuarios'::regclass
                      AND contype = 'c'
                      AND pg_get_constraintdef(oid) ILIKE '%rol%'
                LOOP
                    EXECUTE format('ALTER TABLE usuarios DROP CONSTRAINT IF EXISTS %I', cname);
                END LOOP;
            END $$;
        """)
        cur.execute("""
            UPDATE usuarios
            SET rol = 'ADMINISTRADOR'
            WHERE UPPER(rol) IN ('DUENO', 'DUEÑO', 'ADMIN');
        """)
        cur.execute("""
            UPDATE usuarios
            SET rol = 'COLABORADOR'
            WHERE UPPER(rol) = 'EMPLEADO';
        """)
        cur.execute("""
            ALTER TABLE usuarios
            ADD CONSTRAINT usuarios_rol_check
            CHECK (rol IN ('ADMINISTRADOR', 'COLABORADOR'));
        """)
        cur.execute("""
            ALTER TABLE usuarios
            ADD COLUMN IF NOT EXISTS logo_url TEXT;
        """)
        for ddl_u in (
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS logo_pos_x INT DEFAULT 50;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS logo_pos_y INT DEFAULT 50;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS logo_zoom INT DEFAULT 100;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS email_verificado BOOLEAN NOT NULL DEFAULT TRUE;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS codigo_verificacion VARCHAR(12);",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS codigo_expira TIMESTAMP;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS reset_codigo VARCHAR(12);",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS reset_expira TIMESTAMP;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS delete_codigo VARCHAR(12);",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS delete_expira TIMESTAMP;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS tema_color VARCHAR(30) NOT NULL DEFAULT 'asissta';",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS accesibilidad_json TEXT DEFAULT '{}';",
        ):
            cur.execute(ddl_u)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cortes_caja (
                id SERIAL PRIMARY KEY,
                fecha_corte TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                usuario_id INT REFERENCES usuarios(id) ON DELETE SET NULL,
                usuario_nombre VARCHAR(100) NOT NULL,
                total_pedidos INT NOT NULL DEFAULT 0,
                total_ventas DECIMAL(10,2) NOT NULL DEFAULT 0,
                total_restaurante DECIMAL(10,2) NOT NULL DEFAULT 0,
                total_domicilio DECIMAL(10,2) NOT NULL DEFAULT 0,
                efectivo_contado DECIMAL(10,2),
                diferencia DECIMAL(10,2) DEFAULT 0,
                notas TEXT
            );
        """)
        cur.execute("""
            ALTER TABLE pedidos
            ADD COLUMN IF NOT EXISTS corte_id INT REFERENCES cortes_caja(id) ON DELETE SET NULL;
        """)
        cur.execute("""
            ALTER TABLE pedidos
            ADD COLUMN IF NOT EXISTS modificado_en TIMESTAMP;
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS categorias (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(50) UNIQUE NOT NULL
            );
        """)
        for cat_nombre in CATEGORIAS_DEFAULT:
            cur.execute(
                """
                INSERT INTO categorias (nombre)
                VALUES (%s)
                ON CONFLICT (nombre) DO NOTHING;
                """,
                (cat_nombre,),
            )
        cur.execute("""
            INSERT INTO categorias (nombre)
            SELECT DISTINCT TRIM(categoria)
            FROM productos
            WHERE categoria IS NOT NULL AND TRIM(categoria) <> ''
            ON CONFLICT (nombre) DO NOTHING;
        """)
        cur.execute("""
            ALTER TABLE productos
            ADD COLUMN IF NOT EXISTS descripcion TEXT;
        """)
        cur.execute("""
            ALTER TABLE pedidos
            ADD COLUMN IF NOT EXISTS cliente_id INT REFERENCES clientes(id);
        """)
        cur.execute("""
            ALTER TABLE pedidos
            ADD COLUMN IF NOT EXISTS modalidad_restaurante VARCHAR(20);
        """)
        cur.execute("""
            UPDATE pedidos
            SET modalidad_restaurante = 'COMER_AQUI'
            WHERE UPPER(tipo_entrega) = 'RESTAURANTE'
              AND (modalidad_restaurante IS NULL OR TRIM(modalidad_restaurante) = '');
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS configuracion_filtros (
                clave VARCHAR(50) PRIMARY KEY,
                habilitado BOOLEAN NOT NULL DEFAULT TRUE
            );
        """)
        for clave, valor in FILTROS_DEFAULT.items():
            cur.execute(
                """
                INSERT INTO configuracion_filtros (clave, habilitado)
                VALUES (%s, %s)
                ON CONFLICT (clave) DO NOTHING;
                """,
                (clave, valor),
            )
        cur.execute("""
            CREATE TABLE IF NOT EXISTS configuracion_notificaciones (
                id INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
                sonido_activo BOOLEAN NOT NULL DEFAULT TRUE,
                sonido_tipo VARCHAR(40) NOT NULL DEFAULT 'campana',
                volumen INT NOT NULL DEFAULT 85,
                duracion_segundos INT NOT NULL DEFAULT 5
            );
        """)
        cur.execute("""
            ALTER TABLE configuracion_notificaciones
            ADD COLUMN IF NOT EXISTS volumen INT NOT NULL DEFAULT 85;
        """)
        cur.execute("""
            ALTER TABLE configuracion_notificaciones
            ADD COLUMN IF NOT EXISTS duracion_segundos INT NOT NULL DEFAULT 5;
        """)
        cur.execute("""
            INSERT INTO configuracion_notificaciones (id, sonido_activo, sonido_tipo, volumen, duracion_segundos)
            VALUES (1, TRUE, 'campana', 85, 5)
            ON CONFLICT (id) DO NOTHING;
        """)
        cur.execute("ALTER TABLE pedidos DROP COLUMN IF EXISTS mesa_id;")
        cur.execute("DROP TABLE IF EXISTS reservas_mesa CASCADE;")
        cur.execute("DROP TABLE IF EXISTS mesas CASCADE;")
        for nombre_prod, desc in _DESCRIPCIONES_SEMILLA.items():
            cur.execute(
                """
                UPDATE productos
                SET descripcion = %s
                WHERE nombre = %s AND (descripcion IS NULL OR descripcion = '');
                """,
                (desc, nombre_prod),
            )


def _requiere_login(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "usuario" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "No autenticado."}), 401
            return redirect(url_for("panel.vista_login"))
        return f(*args, **kwargs)
    return wrapper


def _requiere_dueno(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        usuario = session.get("usuario")
        if not usuario:
            if request.path.startswith("/api/"):
                return jsonify({"error": "No autenticado."}), 401
            return redirect(url_for("panel.vista_login"))
        if not _es_admin(usuario):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Acceso exclusivo para el rol de Administrador."}), 403
            return redirect(url_for("panel.vista_empleado"))
        return f(*args, **kwargs)
    return wrapper


_requiere_admin = _requiere_dueno


# ============================================================
#  Vistas HTML
# ============================================================

@panel_bp.route("/favicon.ico", methods=["GET"])
def favicon():
    return send_from_directory(
        Path(__file__).resolve().parent / "static",
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
    )


@panel_bp.route("/", methods=["GET"])
def inicio():
    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("panel.vista_login"))
    return redirect(url_for("panel.vista_empleado"))


@panel_bp.route("/login", methods=["GET"])
def vista_login():
    usuario = session.get("usuario")
    if usuario:
        return redirect(url_for("panel.vista_empleado"))
    return render_template("login.html")


@panel_bp.route("/registro", methods=["GET"])
def vista_registro():
    usuario = session.get("usuario")
    if usuario:
        return redirect(url_for("panel.vista_empleado"))
    return render_template("registro.html")


@panel_bp.route("/recuperar", methods=["GET"])
def vista_recuperar():
    return render_template("recuperar.html")


@panel_bp.route("/empleado", methods=["GET"])
@panel_bp.route("/pedidos", methods=["GET"])
@_requiere_login
def vista_empleado():
    usuario = dict(session["usuario"])
    usuario["rol"] = _normalizar_rol(usuario.get("rol"))
    session["usuario"] = usuario
    return render_template("empleado.html", usuario=usuario)


@panel_bp.route("/dueno", methods=["GET"])
@panel_bp.route("/admin", methods=["GET"])
@_requiere_dueno
def vista_dueno():
    usuario = dict(session["usuario"])
    usuario["rol"] = _normalizar_rol(usuario.get("rol"))
    session["usuario"] = usuario
    return render_template("dueno.html", usuario=usuario)


# ============================================================
#  API de Autenticación (Login / Registro / Logout)
# ============================================================

@panel_bp.route("/api/auth/register", methods=["POST"])
def api_register():
    if not _verificar_rate_limit("auth_register", max_intentos=10, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos. Espera unos minutos e intenta de nuevo."}), 429
    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre") or "").strip()
    correo = (data.get("correo") or "").strip().lower()
    password = data.get("password") or ""
    rol = _normalizar_rol(data.get("rol") or "COLABORADOR")

    if not nombre or not correo or len(password) < 6:
        return jsonify({
            "error": "Completa nombre, correo y una contraseña de al menos 6 caracteres."
        }), 400

    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", correo):
        return jsonify({"error": "Ingresa un correo electrónico válido."}), 400

    pw_hash = generate_password_hash(password)
    codigo = _generar_codigo_6()
    expira = datetime.now() + timedelta(minutes=15)

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, COALESCE(email_verificado, TRUE)
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s)
                LIMIT 1;
                """,
                (correo,),
            )
            existente = cur.fetchone()
            if existente:
                if existente[1]:
                    return jsonify({"error": "Ese correo electrónico ya está registrado."}), 409
                # Si la cuenta existía pero nunca se verificó (ej. fallo previo de correo), regenera datos y código
                cur.execute(
                    """
                    UPDATE usuarios
                    SET nombre = %s,
                        password_hash = %s,
                        rol = %s,
                        codigo_verificacion = %s,
                        codigo_expira = %s
                    WHERE id = %s
                    RETURNING id, nombre, correo, rol;
                    """,
                    (nombre, pw_hash, rol, codigo, expira, existente[0]),
                )
                row = cur.fetchone()
            else:
                cur.execute(
                    """
                    INSERT INTO usuarios (nombre, correo, password_hash, rol, email_verificado, codigo_verificacion, codigo_expira)
                    VALUES (%s, %s, %s, %s, FALSE, %s, %s)
                    RETURNING id, nombre, correo, rol;
                    """,
                    (nombre, correo, pw_hash, rol, codigo, expira),
                )
                row = cur.fetchone()
    except psycopg2.errors.UniqueViolation:
        return jsonify({"error": "Ese correo electrónico ya está registrado."}), 409
    except psycopg2.Error as e:
        return _error_interno("Error de base de datos", e)

    enviado, err_smtp = _enviar_correo(
        correo,
        "Asissta — Código de verificación de correo",
        f"Hola {nombre},\n\nTu código de verificación para activar tu cuenta en Asissta es:\n\n{codigo}\n\nEste código vence en 15 minutos.",
        codigo_resaltado=codigo,
    )

    resp = _adjuntar_estado_envio_correo(
        {
            "ok": True,
            "requires_verification": True,
            "correo": row[2],
        },
        enviado,
        err_smtp,
        codigo,
    )
    return jsonify(resp), 201


@panel_bp.route("/api/auth/verify-email", methods=["POST"])
def api_verify_email():
    if not _verificar_rate_limit("auth_verify", max_intentos=12, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos de verificación. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or "").strip().lower()
    codigo = (data.get("codigo") or "").strip()

    if not correo or not codigo:
        return jsonify({"error": "Ingresa tu correo y el código de 6 dígitos."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nombre, correo, rol, codigo_verificacion, codigo_expira, email_verificado
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s)
                LIMIT 1;
                """,
                (correo,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "No se encontró una cuenta con ese correo."}), 404

            if row[6]:
                return jsonify({"error": "Esta cuenta ya está verificada. Inicia sesión con tu contraseña."}), 400

            if not row[4] or not hmac.compare_digest(str(row[4]), codigo):
                return jsonify({"error": "El código de verificación es incorrecto."}), 400
            if row[5] is not None and row[5] < datetime.now():
                return jsonify({"error": "El código expiró. Solicita uno nuevo."}), 400
            cur.execute(
                """
                UPDATE usuarios
                SET email_verificado = TRUE,
                    codigo_verificacion = NULL,
                    codigo_expira = NULL
                WHERE id = %s;
                """,
                (row[0],),
            )
    except psycopg2.Error as e:
        return _error_interno("Error al verificar el correo", e)

    rol_norm = _normalizar_rol(row[3])
    usuario_sesion = {
        "id": row[0],
        "nombre": row[1],
        "correo": row[2],
        "rol": rol_norm,
    }
    session["usuario"] = usuario_sesion
    destino = "/empleado"
    return jsonify({"ok": True, "usuario": usuario_sesion, "redirect": destino})


@panel_bp.route("/api/auth/resend-code", methods=["POST"])
def api_resend_code():
    if not _verificar_rate_limit("auth_resend", max_intentos=8, ventana_seg=300):
        return jsonify({"error": "Demasiadas solicitudes de código. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or "").strip().lower()
    if not correo:
        return jsonify({"error": "Ingresa tu correo electrónico."}), 400

    codigo = _generar_codigo_6()
    expira = datetime.now() + timedelta(minutes=15)

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                SET codigo_verificacion = %s, codigo_expira = %s
                WHERE LOWER(correo) = LOWER(%s) AND email_verificado = FALSE
                RETURNING nombre, correo;
                """,
                (codigo, expira, correo),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "No hay una cuenta pendiente de verificación con ese correo."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al reenviar código", e)

    enviado, err_smtp = _enviar_correo(
        row[1],
        "Asissta — Nuevo código de verificación",
        f"Hola {row[0]},\n\nTu nuevo código de verificación es:\n\n{codigo}\n\nVence en 15 minutos.",
        codigo_resaltado=codigo,
    )
    resp = _adjuntar_estado_envio_correo({"ok": True}, enviado, err_smtp, codigo)
    return jsonify(resp)


@panel_bp.route("/api/auth/forgot-password", methods=["POST"])
def api_forgot_password():
    if not _verificar_rate_limit("auth_forgot", max_intentos=8, ventana_seg=300):
        return jsonify({"error": "Demasiadas solicitudes de recuperación. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or data.get("email") or "").strip().lower()
    if not correo:
        return jsonify({"error": "Ingresa tu correo electrónico de Google registrado."}), 400
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", correo):
        return jsonify({"error": "Ingresa un correo electrónico válido (ej. tu_correo@gmail.com)."}), 400

    codigo = _generar_codigo_6()
    expira = datetime.now() + timedelta(minutes=15)

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                SET reset_codigo = %s, reset_expira = %s
                WHERE LOWER(correo) = LOWER(%s)
                RETURNING nombre, correo;
                """,
                (codigo, expira, correo),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "No existe una cuenta registrada con ese correo."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al generar código de recuperación", e)

    enviado, err_smtp = _enviar_correo(
        row[1],
        "Asissta — Código para recuperar tu contraseña",
        (
            f"Hola {row[0]},\n\n"
            "Recibimos una solicitud para restablecer la contraseña de tu cuenta en Asissta.\n"
            "Ingresa este código de 6 dígitos en la pantalla de inicio de sesión para crear una nueva contraseña:\n\n"
            f"{codigo}\n\n"
            "Este código vence en 15 minutos. Si no solicitaste este cambio, ignora este mensaje."
        ),
        codigo_resaltado=codigo,
    )
    resp = _adjuntar_estado_envio_correo({"ok": True, "correo": row[1]}, enviado, err_smtp, codigo)
    return jsonify(resp)


@panel_bp.route("/api/auth/verify-reset-code", methods=["POST"])
def api_verify_reset_code():
    """Valida que el código de recuperación de 6 dígitos siga vigente antes de cambiar la clave."""
    if not _verificar_rate_limit("auth_reset_check", max_intentos=12, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or data.get("email") or "").strip().lower()
    codigo = (data.get("codigo") or "").strip()
    if not correo or len(codigo) < 6:
        return jsonify({"error": "Ingresa tu correo y el código de 6 dígitos."}), 400
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT reset_codigo, reset_expira
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s)
                LIMIT 1;
                """,
                (correo,),
            )
            row = cur.fetchone()
            if not row or not row[0] or not hmac.compare_digest(str(row[0]), codigo):
                return jsonify({"error": "El código de recuperación es incorrecto."}), 400
            if row[1] is not None and row[1] < datetime.now():
                return jsonify({"error": "El código expiró. Solicita uno nuevo."}), 400
    except psycopg2.Error as e:
        return _error_interno("Error al validar el código", e)
    return jsonify({"ok": True})


@panel_bp.route("/api/auth/reset-password", methods=["POST"])
def api_reset_password():
    if not _verificar_rate_limit("auth_reset", max_intentos=10, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos de restablecimiento. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or "").strip().lower()
    codigo = (data.get("codigo") or "").strip()
    password_nueva = data.get("password_nueva") or ""

    if not correo or not codigo or len(password_nueva) < 6:
        return jsonify({
            "error": "Completa correo, código de recuperación y una nueva contraseña de al menos 6 caracteres."
        }), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, reset_codigo, reset_expira
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s)
                LIMIT 1;
                """,
                (correo,),
            )
            row = cur.fetchone()
            if not row or not row[1] or not hmac.compare_digest(str(row[1]), codigo):
                return jsonify({"error": "El código de recuperación es inválido."}), 400
            if row[2] is not None and row[2] < datetime.now():
                return jsonify({"error": "El código de recuperación expiró. Solicita uno nuevo."}), 400

            nuevo_hash = generate_password_hash(password_nueva)
            cur.execute(
                """
                UPDATE usuarios
                SET password_hash = %s,
                    reset_codigo = NULL,
                    reset_expira = NULL,
                    email_verificado = TRUE
                WHERE id = %s;
                """,
                (nuevo_hash, row[0]),
            )
    except psycopg2.Error as e:
        return _error_interno("Error al restablecer la contraseña", e)

    return jsonify({"ok": True, "redirect": "/login"})


@panel_bp.route("/api/auth/login", methods=["POST"])
def api_login():
    if not _verificar_rate_limit("auth_login", max_intentos=15, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos de inicio de sesión. Espera unos minutos."}), 429
    data = request.get_json(silent=True) or {}
    identificador = (data.get("username") or "").strip()
    password = data.get("password") or ""
    remember = bool(data.get("remember"))

    if not identificador or not password:
        return jsonify({"error": "Ingresa tu correo/usuario y contraseña."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nombre, correo, password_hash, rol, COALESCE(email_verificado, TRUE)
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s) OR LOWER(nombre) = LOWER(%s)
                ORDER BY (LOWER(correo) = LOWER(%s)) DESC, id ASC
                LIMIT 1;
                """,
                (identificador, identificador, identificador),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error de base de datos", e)

    if not row or not check_password_hash(row[3], password):
        return jsonify({"error": "Correo/usuario o contraseña incorrectos."}), 401

    if not row[5]:
        return jsonify({
            "error": "Tu correo electrónico aún no está verificado. Ingresa el código enviado a tu correo.",
            "requires_verification": True,
            "correo": row[2],
        }), 403

    session.permanent = remember
    rol_norm = _normalizar_rol(row[4])
    usuario_sesion = {
        "id": row[0],
        "nombre": row[1],
        "correo": row[2],
        "rol": rol_norm,
    }
    session["usuario"] = usuario_sesion
    destino = "/empleado"
    return jsonify({"ok": True, "usuario": usuario_sesion, "redirect": destino})


@panel_bp.route("/api/auth/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True, "redirect": "/login"})


@panel_bp.route("/api/auth/me", methods=["GET"])
@_requiere_login
def api_me():
    return jsonify({"usuario": session["usuario"]})


# ============================================================
#  API de Pedidos (Empleado y Dueño)
# ============================================================

@panel_bp.route("/api/pedidos", methods=["GET"])
@_requiere_login
def api_listar_pedidos():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    p.id,
                    TO_CHAR(p.fecha, 'HH24:MI') AS hora,
                    p.tipo_entrega,
                    p.modalidad_restaurante,
                    COALESCE(p.total, 0) AS total,
                    COALESCE(p.estado, 'PENDIENTE') AS estado,
                    COALESCE(c_ped.nombre, c_dom.nombre, 'Cliente Telefónico') AS cliente_nombre,
                    COALESCE(c_ped.telefono, c_dom.telefono, 'Sin teléfono') AS cliente_telefono,
                    ed.direccion,
                    ed.referencias,
                    ed.ciudad,
                    ed.codigo_postal,
                    TO_CHAR(p.modificado_en, 'HH24:MI') AS modificado_hora
                FROM pedidos p
                LEFT JOIN clientes c_ped ON c_ped.id = p.cliente_id
                LEFT JOIN envios_domicilio ed ON ed.pedido_id = p.id
                LEFT JOIN clientes c_dom ON c_dom.id = ed.cliente_id
                ORDER BY p.id DESC;
            """)
            filas_pedidos = cur.fetchall()

            cur.execute("""
                SELECT
                    dp.pedido_id,
                    dp.producto_id,
                    dp.cantidad,
                    COALESCE(pr.nombre, 'Producto #' || dp.producto_id) AS nombre,
                    dp.precio_unitario
                FROM detalle_pedido dp
                LEFT JOIN productos pr ON pr.id = dp.producto_id
                ORDER BY dp.id ASC;
            """)
            filas_detalles = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar pedidos", e)

    items_por_pedido = {}
    for pedido_id, producto_id, cantidad, nombre_prod, precio_unit in filas_detalles:
        subtotal = float(cantidad) * float(precio_unit)
        items_por_pedido.setdefault(pedido_id, []).append({
            "product_id": int(producto_id),
            "qty": int(cantidad),
            "name": nombre_prod,
            "unit_price": float(precio_unit),
            "price": round(subtotal, 2),
        })

    pedidos = []
    for row in filas_pedidos:
        (
            pid,
            hora,
            tipo_entrega,
            modalidad_restaurante,
            total_db,
            estado,
            cliente_nombre,
            cliente_telefono,
            direccion,
            referencias,
            ciudad,
            codigo_postal,
            modificado_hora,
        ) = row

        items = items_por_pedido.get(pid, [])
        suma_items = round(sum(i["price"] for i in items), 2)
        total = float(total_db) if float(total_db) > 0 else suma_items

        tipo_norm = (tipo_entrega or "RESTAURANTE").strip().upper()
        estado_norm = _normalizar_estado_pedido(estado)
        modalidad_norm = _normalizar_modalidad_restaurante(tipo_norm, modalidad_restaurante)
        pedido_obj = {
            "id": str(pid),
            "time": hora or "--:--",
            "modified_at": modificado_hora or None,
            "type": tipo_norm,
            "restaurant_mode": modalidad_norm,
            "status": estado_norm,
            "customer": cliente_nombre,
            "phone": cliente_telefono,
            "items": items,
            "total": round(total, 2),
        }

        if pedido_obj["type"] == "DOMICILIO":
            pedido_obj["delivery"] = {
                "address": direccion or "Dirección no especificada",
                "references": referencias or "Sin referencias adicionales",
                "city": ciudad or "No especificada",
                "zip": codigo_postal or "S/N",
            }

        pedidos.append(pedido_obj)

    return jsonify({"pedidos": pedidos})


def _resolver_cliente_id(cur, nombre: str, telefono: str) -> int:
    tel = (telefono or "").strip() or "Mostrador"
    nom = (nombre or "").strip() or "Cliente"
    if tel != "Mostrador":
        cur.execute("SELECT id FROM clientes WHERE telefono = %s LIMIT 1;", (tel,))
        row = cur.fetchone()
        if row:
            cur.execute("UPDATE clientes SET nombre = %s WHERE id = %s;", (nom, row[0]))
            return row[0]
    cur.execute(
        "INSERT INTO clientes (nombre, telefono) VALUES (%s, %s) RETURNING id;",
        (nom, tel),
    )
    return cur.fetchone()[0]


def _preparar_items_pedido(cur, items_in):
    if not isinstance(items_in, list) or len(items_in) == 0:
        return None, "Agrega al menos un producto al pedido."
    preparados = []
    total = 0.0
    for it in items_in:
        try:
            prod_id = int(it.get("product_id"))
            qty = int(it.get("qty"))
            if qty < 1:
                raise ValueError()
        except (TypeError, ValueError, AttributeError):
            return None, "Verifica los productos y cantidades del pedido."
        cur.execute("SELECT precio FROM productos WHERE id = %s;", (prod_id,))
        row_p = cur.fetchone()
        if not row_p:
            return None, f"El producto #{prod_id} no existe en el menú."
        precio_unit = float(row_p[0])
        total += precio_unit * qty
        preparados.append((prod_id, qty, precio_unit))
    return (preparados, round(total, 2)), None


@panel_bp.route("/api/pedidos", methods=["POST"])
@_requiere_login
def api_crear_pedido():
    data = request.get_json(silent=True) or {}
    cliente_nombre = (data.get("customer") or "").strip()
    cliente_telefono = (data.get("phone") or "").strip()
    tipo = (data.get("type") or "RESTAURANTE").strip().upper()
    if tipo not in ("RESTAURANTE", "DOMICILIO"):
        return jsonify({"error": "Tipo de entrega inválido."}), 400
    estado = _normalizar_estado_pedido(data.get("status") or "PENDIENTE")
    modalidad = _normalizar_modalidad_restaurante(tipo, data.get("restaurant_mode"))
    delivery = data.get("delivery") or {}

    if not cliente_nombre:
        return jsonify({"error": "El nombre del cliente es obligatorio."}), 400
    if tipo == "DOMICILIO" and not (delivery.get("address") or "").strip():
        return jsonify({"error": "La dirección es obligatoria para envíos a domicilio."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            res_items, err = _preparar_items_pedido(cur, data.get("items"))
            if err:
                return jsonify({"error": err}), 400
            preparados, total = res_items

            cliente_id = _resolver_cliente_id(cur, cliente_nombre, cliente_telefono)
            cur.execute(
                """
                INSERT INTO pedidos (tipo_entrega, modalidad_restaurante, total, estado, cliente_id)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (tipo, modalidad, total, estado, cliente_id),
            )
            pedido_id = cur.fetchone()[0]

            for prod_id, qty, precio_unit in preparados:
                cur.execute(
                    """
                    INSERT INTO detalle_pedido (pedido_id, producto_id, cantidad, precio_unitario)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (pedido_id, prod_id, qty, precio_unit),
                )

            if tipo == "DOMICILIO":
                cur.execute(
                    """
                    INSERT INTO envios_domicilio (pedido_id, cliente_id, direccion, referencias, ciudad, codigo_postal)
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        pedido_id,
                        cliente_id,
                        (delivery.get("address") or "").strip(),
                        (delivery.get("references") or "").strip() or None,
                        (delivery.get("city") or "").strip() or None,
                        (delivery.get("zip") or "").strip() or None,
                    ),
                )
    except psycopg2.Error as e:
        return _error_interno("Error al crear el pedido", e)

    return jsonify({"ok": True, "id": str(pedido_id), "total": total}), 201


@panel_bp.route("/api/pedidos/<int:pedido_id>", methods=["PUT"])
@_requiere_login
def api_modificar_pedido(pedido_id: int):
    data = request.get_json(silent=True) or {}
    cliente_nombre = (data.get("customer") or "").strip()
    cliente_telefono = (data.get("phone") or "").strip()
    tipo = (data.get("type") or "RESTAURANTE").strip().upper()
    if tipo not in ("RESTAURANTE", "DOMICILIO"):
        return jsonify({"error": "Tipo de entrega inválido."}), 400
    estado = _normalizar_estado_pedido(data.get("status") or "PENDIENTE")
    modalidad = _normalizar_modalidad_restaurante(tipo, data.get("restaurant_mode"))
    delivery = data.get("delivery") or {}

    if not cliente_nombre:
        return jsonify({"error": "El nombre del cliente es obligatorio."}), 400
    if tipo == "DOMICILIO" and not (delivery.get("address") or "").strip():
        return jsonify({"error": "La dirección es obligatoria para envíos a domicilio."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM pedidos WHERE id = %s;", (pedido_id,))
            if not cur.fetchone():
                return jsonify({"error": "Pedido no encontrado."}), 404

            res_items, err = _preparar_items_pedido(cur, data.get("items"))
            if err:
                return jsonify({"error": err}), 400
            preparados, total = res_items

            cliente_id = _resolver_cliente_id(cur, cliente_nombre, cliente_telefono)
            cur.execute(
                """
                UPDATE pedidos
                SET tipo_entrega = %s,
                    modalidad_restaurante = %s,
                    total = %s,
                    estado = %s,
                    cliente_id = %s,
                    modificado_en = CURRENT_TIMESTAMP
                WHERE id = %s;
                """,
                (tipo, modalidad, total, estado, cliente_id, pedido_id),
            )

            cur.execute("DELETE FROM detalle_pedido WHERE pedido_id = %s;", (pedido_id,))
            for prod_id, qty, precio_unit in preparados:
                cur.execute(
                    """
                    INSERT INTO detalle_pedido (pedido_id, producto_id, cantidad, precio_unitario)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (pedido_id, prod_id, qty, precio_unit),
                )

            if tipo == "DOMICILIO":
                cur.execute(
                    """
                    INSERT INTO envios_domicilio (pedido_id, cliente_id, direccion, referencias, ciudad, codigo_postal)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (pedido_id) DO UPDATE
                        SET cliente_id = EXCLUDED.cliente_id,
                            direccion = EXCLUDED.direccion,
                            referencias = EXCLUDED.referencias,
                            ciudad = EXCLUDED.ciudad,
                            codigo_postal = EXCLUDED.codigo_postal;
                    """,
                    (
                        pedido_id,
                        cliente_id,
                        (delivery.get("address") or "").strip(),
                        (delivery.get("references") or "").strip() or None,
                        (delivery.get("city") or "").strip() or None,
                        (delivery.get("zip") or "").strip() or None,
                    ),
                )
            else:
                cur.execute("DELETE FROM envios_domicilio WHERE pedido_id = %s;", (pedido_id,))
    except psycopg2.Error as e:
        return _error_interno("Error al modificar el pedido", e)

    return jsonify({"ok": True, "id": str(pedido_id), "total": total})


@panel_bp.route("/api/pedidos/<int:pedido_id>/estado", methods=["PATCH"])
@_requiere_login
def api_actualizar_estado_pedido(pedido_id: int):
    data = request.get_json(silent=True) or {}
    nuevo_estado = _normalizar_estado_pedido(data.get("estado") or "TOMADO")
    modalidad_in = data.get("modalidad_restaurante")

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            if modalidad_in is not None:
                mod_norm = _normalizar_modalidad_restaurante("RESTAURANTE", modalidad_in)
                cur.execute(
                    """
                    UPDATE pedidos
                    SET estado = %s,
                        modalidad_restaurante = CASE
                            WHEN UPPER(tipo_entrega) = 'RESTAURANTE' THEN %s
                            ELSE NULL
                        END
                    WHERE id = %s
                    RETURNING id, estado, modalidad_restaurante;
                    """,
                    (nuevo_estado, mod_norm, pedido_id),
                )
            else:
                cur.execute(
                    "UPDATE pedidos SET estado = %s WHERE id = %s RETURNING id, estado, modalidad_restaurante;",
                    (nuevo_estado, pedido_id),
                )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Pedido no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al actualizar pedido", e)

    return jsonify({
        "ok": True,
        "id": str(row[0]),
        "status": _normalizar_estado_pedido(row[1]),
        "restaurant_mode": row[2],
    })


@panel_bp.route("/api/pedidos/<int:pedido_id>", methods=["DELETE"])
@_requiere_login
def api_eliminar_pedido(pedido_id: int):
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM pedidos WHERE id = %s RETURNING id;", (pedido_id,))
            borrado = cur.fetchone()
            if not borrado:
                return jsonify({"error": "Pedido no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al eliminar pedido", e)

    return jsonify({"ok": True, "id": str(pedido_id)})


# ============================================================
#  API de Configuración de Filtros (Lectura: todos | Escritura: Dueño)
# ============================================================

@panel_bp.route("/api/config/filtros", methods=["GET"])
@_requiere_login
def api_obtener_filtros():
    filtros = dict(FILTROS_DEFAULT)
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT clave, habilitado FROM configuracion_filtros;")
            for clave, habilitado in cur.fetchall():
                if clave in filtros:
                    filtros[clave] = bool(habilitado)
    except psycopg2.Error as e:
        return _error_interno("Error al consultar configuración de filtros", e)

    return jsonify({"filtros": filtros})


@panel_bp.route("/api/config/filtros", methods=["PUT"])
@_requiere_dueno
def api_guardar_filtros():
    data = request.get_json(silent=True) or {}
    filtros_in = data.get("filtros") if isinstance(data.get("filtros"), dict) else data

    actualizados = {}
    for clave in FILTROS_DEFAULT:
        if clave in filtros_in:
            actualizados[clave] = bool(filtros_in[clave])

    if not actualizados:
        return jsonify({"error": "No se enviaron filtros válidos para actualizar."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            for clave, valor in actualizados.items():
                cur.execute(
                    """
                    INSERT INTO configuracion_filtros (clave, habilitado)
                    VALUES (%s, %s)
                    ON CONFLICT (clave) DO UPDATE
                        SET habilitado = EXCLUDED.habilitado;
                    """,
                    (clave, valor),
                )
            cur.execute("SELECT clave, habilitado FROM configuracion_filtros;")
            filtros = dict(FILTROS_DEFAULT)
            for clave, habilitado in cur.fetchall():
                if clave in filtros:
                    filtros[clave] = bool(habilitado)
    except psycopg2.Error as e:
        return _error_interno("Error al guardar configuración de filtros", e)

    return jsonify({"ok": True, "filtros": filtros})


# ============================================================
#  API de Notificaciones Sonoras de Nuevos Pedidos
#  (Lectura: todos los usuarios | Escritura: solo Administrador)
# ============================================================

SONIDOS_VALIDOS = (
    "campana",
    "chime",
    "doble_tono",
    "marimba",
    "cristal",
    "alerta_rapida",
)


@panel_bp.route("/api/config/notificaciones", methods=["GET"])
@_requiere_login
def api_obtener_notificaciones():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT sonido_activo, sonido_tipo,
                       COALESCE(volumen, 85),
                       COALESCE(duracion_segundos, 5)
                FROM configuracion_notificaciones
                WHERE id = 1;
                """
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar notificaciones", e)

    if not row:
        return jsonify({
            "sonido_activo": True,
            "sonido_tipo": "campana",
            "volumen": 85,
            "duracion_segundos": 5,
            "sonidos_validos": list(SONIDOS_VALIDOS),
        })

    tipo = row[1] if row[1] in SONIDOS_VALIDOS else "campana"
    volumen = max(0, min(100, int(row[2])))
    duracion = max(1, min(120, int(row[3])))
    return jsonify({
        "sonido_activo": bool(row[0]),
        "sonido_tipo": tipo,
        "volumen": volumen,
        "duracion_segundos": duracion,
        "sonidos_validos": list(SONIDOS_VALIDOS),
    })


@panel_bp.route("/api/config/notificaciones", methods=["PUT"])
@_requiere_dueno
def api_guardar_notificaciones():
    data = request.get_json(silent=True) or {}
    sonido_activo = bool(data.get("sonido_activo", True))
    sonido_tipo = (data.get("sonido_tipo") or "campana").strip().lower()

    if sonido_tipo not in SONIDOS_VALIDOS:
        return jsonify({
            "error": f"Sonido inválido. Opciones permitidas: {', '.join(SONIDOS_VALIDOS)}."
        }), 400

    try:
        volumen = int(data.get("volumen", 85))
    except (TypeError, ValueError):
        return jsonify({"error": "El volumen debe ser un número entre 0 y 100."}), 400
    volumen = max(0, min(100, volumen))

    try:
        duracion = int(data.get("duracion_segundos", 5))
    except (TypeError, ValueError):
        return jsonify({"error": "La duración debe ser un número entre 1 y 120 segundos."}), 400
    if duracion < 1 or duracion > 120:
        return jsonify({"error": "La duración de la notificación debe estar entre 1 y 120 segundos."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO configuracion_notificaciones (id, sonido_activo, sonido_tipo, volumen, duracion_segundos)
                VALUES (1, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET sonido_activo = EXCLUDED.sonido_activo,
                    sonido_tipo = EXCLUDED.sonido_tipo,
                    volumen = EXCLUDED.volumen,
                    duracion_segundos = EXCLUDED.duracion_segundos
                RETURNING sonido_activo, sonido_tipo, volumen, duracion_segundos;
                """,
                (sonido_activo, sonido_tipo, volumen, duracion),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al guardar notificaciones", e)

    return jsonify({
        "ok": True,
        "sonido_activo": bool(row[0]),
        "sonido_tipo": row[1],
        "volumen": int(row[2]),
        "duracion_segundos": int(row[3]),
    })


# ============================================================
#  API de Productos del Menú (Lectura: todos | Escritura: Administrador)
# ============================================================

@panel_bp.route("/api/productos", methods=["GET"])
@_requiere_login
def api_listar_productos():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, nombre, precio, COALESCE(categoria, 'Otro'), COALESCE(descripcion, '')
                FROM productos
                ORDER BY id DESC;
            """)
            filas = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar productos", e)

    productos = [
        {
            "id": row[0],
            "nombre": row[1],
            "precio": float(row[2]),
            "categoria": row[3],
            "descripcion": row[4],
        }
        for row in filas
    ]
    return jsonify({"productos": productos})


@panel_bp.route("/api/productos", methods=["POST"])
@_requiere_dueno
def api_agregar_producto():
    data = request.get_json(silent=True) or {}
    nombre_raw = (data.get("nombre") or "").strip()
    categoria = (data.get("categoria") or "").strip()
    descripcion = (data.get("descripcion") or "").strip()

    try:
        precio = float(data.get("precio"))
        if not math.isfinite(precio) or precio <= 0:
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"error": "Ingresa un precio válido mayor a 0."}), 400

    if not nombre_raw:
        return jsonify({"error": "El nombre del producto es obligatorio."}), 400
    if len(nombre_raw) > 100:
        return jsonify({"error": "El nombre del producto no puede superar 100 caracteres."}), 400
    if len(categoria) > 50:
        return jsonify({"error": "La categoría no puede superar 50 caracteres."}), 400

    # Formato Title Case por palabra para mantener consistencia con el prompt del bot de voz
    nombre = " ".join(w.capitalize() for w in nombre_raw.split())

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO productos (nombre, precio, categoria, descripcion)
                VALUES (%s, %s, %s, %s)
                RETURNING id, nombre, precio, COALESCE(categoria, ''), COALESCE(descripcion, '');
                """,
                (nombre, precio, categoria or None, descripcion or None),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al guardar el producto", e)

    return jsonify({
        "ok": True,
        "producto": {
            "id": row[0],
            "nombre": row[1],
            "precio": float(row[2]),
            "categoria": row[3],
            "descripcion": row[4],
        },
    }), 201


@panel_bp.route("/api/productos/<int:prod_id>", methods=["PUT"])
@_requiere_dueno
def api_actualizar_producto(prod_id: int):
    data = request.get_json(silent=True) or {}
    nombre_raw = (data.get("nombre") or "").strip()
    categoria = (data.get("categoria") or "").strip()
    descripcion = (data.get("descripcion") or "").strip()

    try:
        precio = float(data.get("precio"))
        if not math.isfinite(precio) or precio <= 0:
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"error": "Ingresa un precio válido mayor a 0."}), 400

    if not nombre_raw:
        return jsonify({"error": "El nombre del producto es obligatorio."}), 400
    if len(nombre_raw) > 100:
        return jsonify({"error": "El nombre del producto no puede superar 100 caracteres."}), 400
    if len(categoria) > 50:
        return jsonify({"error": "La categoría no puede superar 50 caracteres."}), 400

    nombre = " ".join(w.capitalize() for w in nombre_raw.split())

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE productos
                SET nombre = %s,
                    precio = %s,
                    categoria = %s,
                    descripcion = %s
                WHERE id = %s
                RETURNING id, nombre, precio, COALESCE(categoria, ''), COALESCE(descripcion, '');
                """,
                (nombre, precio, categoria or None, descripcion or None, prod_id),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Producto no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al actualizar el producto", e)

    return jsonify({
        "ok": True,
        "producto": {
            "id": row[0],
            "nombre": row[1],
            "precio": float(row[2]),
            "categoria": row[3],
            "descripcion": row[4],
        },
    })


@panel_bp.route("/api/productos/<int:prod_id>", methods=["DELETE"])
@_requiere_dueno
def api_eliminar_producto(prod_id: int):
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM productos WHERE id = %s RETURNING id;", (prod_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Producto no encontrado."}), 404
    except psycopg2.errors.ForeignKeyViolation:
        return jsonify({
            "error": "No se puede eliminar este producto porque ya forma parte de pedidos registrados."
        }), 409
    except psycopg2.Error as e:
        return _error_interno("Error al eliminar el producto", e)

    return jsonify({"ok": True, "id": prod_id})


# ============================================================
#  API de Categorías de Alimentos (Lectura: todos | Escritura: Dueño)
# ============================================================

@panel_bp.route("/api/categorias", methods=["GET"])
@_requiere_login
def api_listar_categorias():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT id, nombre FROM categorias ORDER BY nombre ASC;")
            filas = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar categorías", e)

    categorias = [{"id": row[0], "nombre": row[1]} for row in filas]
    return jsonify({"categorias": categorias})


@panel_bp.route("/api/categorias", methods=["POST"])
@_requiere_dueno
def api_agregar_categoria():
    data = request.get_json(silent=True) or {}
    nombre_raw = (data.get("nombre") or "").strip()
    if not nombre_raw:
        return jsonify({"error": "Ingresa el nombre de la categoría."}), 400
    nombre = " ".join(w.capitalize() for w in nombre_raw.split())

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO categorias (nombre)
                VALUES (%s)
                RETURNING id, nombre;
                """,
                (nombre,),
            )
            row = cur.fetchone()
    except psycopg2.errors.UniqueViolation:
        return jsonify({"error": "Esa categoría ya existe."}), 409
    except psycopg2.Error as e:
        return _error_interno("Error al agregar la categoría", e)

    return jsonify({"ok": True, "categoria": {"id": row[0], "nombre": row[1]}}), 201


@panel_bp.route("/api/categorias/<int:cat_id>", methods=["DELETE"])
@_requiere_dueno
def api_eliminar_categoria(cat_id: int):
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM categorias WHERE id = %s RETURNING id, nombre;", (cat_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Categoría no encontrada."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al eliminar la categoría", e)

    return jsonify({"ok": True, "id": row[0], "nombre": row[1]})


# ============================================================
#  API de Gestión de Perfiles de Colaboradores (Solo Administrador)
# ============================================================

@panel_bp.route("/api/usuarios/empleados", methods=["GET"])
@panel_bp.route("/api/usuarios/colaboradores", methods=["GET"])
@_requiere_dueno
def api_listar_empleados():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, nombre, correo,
                       TO_CHAR(fecha_registro, 'DD/MM/YYYY HH24:MI'),
                       COALESCE(email_verificado, TRUE)
                FROM usuarios
                WHERE rol IN ('COLABORADOR', 'EMPLEADO')
                ORDER BY id DESC;
            """)
            filas = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar colaboradores", e)

    empleados = [
        {
            "id": row[0],
            "nombre": row[1],
            "correo": row[2],
            "fecha_registro": row[3] or "",
            "email_verificado": bool(row[4]),
        }
        for row in filas
    ]
    return jsonify({"empleados": empleados, "colaboradores": empleados})


@panel_bp.route("/api/usuarios/empleados", methods=["POST"])
@panel_bp.route("/api/usuarios/colaboradores", methods=["POST"])
@_requiere_dueno
def api_registrar_empleado_por_dueno():
    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre") or "").strip()
    correo = (data.get("correo") or "").strip().lower()
    password = data.get("password") or ""

    if not nombre or not correo or len(password) < 6:
        return jsonify({
            "error": "Completa nombre, correo y una contraseña de al menos 6 caracteres."
        }), 400

    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", correo):
        return jsonify({"error": "Ingresa un correo electrónico válido."}), 400

    pw_hash = generate_password_hash(password)
    codigo = _generar_codigo_6()
    expira = datetime.now() + timedelta(minutes=15)

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO usuarios (nombre, correo, password_hash, rol, email_verificado, codigo_verificacion, codigo_expira)
                VALUES (%s, %s, %s, 'COLABORADOR', FALSE, %s, %s)
                RETURNING id, nombre, correo, TO_CHAR(fecha_registro, 'DD/MM/YYYY HH24:MI');
                """,
                (nombre, correo, pw_hash, codigo, expira),
            )
            row = cur.fetchone()
    except psycopg2.errors.UniqueViolation:
        return jsonify({"error": "Ese correo electrónico ya está registrado."}), 409
    except psycopg2.Error as e:
        return _error_interno("Error al registrar el colaborador", e)

    enviado, err_smtp = _enviar_correo(
        correo,
        "Asissta — Código de verificación de cuenta de colaborador",
        f"Hola {nombre},\n\nEl administrador ha creado tu cuenta de colaborador en Asissta.\nTu código de verificación es:\n\n{codigo}\n\nEste código vence en 15 minutos.",
        codigo_resaltado=codigo,
    )

    perfil_colab = {
        "id": row[0],
        "nombre": row[1],
        "correo": row[2],
        "fecha_registro": row[3] or "",
        "email_verificado": False,
    }
    resp = _adjuntar_estado_envio_correo(
        {
            "ok": True,
            "requires_verification": True,
            "correo": row[2],
            "empleado": perfil_colab,
            "colaborador": perfil_colab,
        },
        enviado,
        err_smtp,
        codigo,
    )
    return jsonify(resp), 201


@panel_bp.route("/api/usuarios/empleados/verificar", methods=["POST"])
@panel_bp.route("/api/usuarios/colaboradores/verificar", methods=["POST"])
@_requiere_dueno
def api_verificar_empleado_por_dueno():
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or "").strip().lower()
    codigo = (data.get("codigo") or "").strip()

    if not correo or not codigo:
        return jsonify({"error": "Ingresa el correo y el código de 6 dígitos."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nombre, correo, TO_CHAR(fecha_registro, 'DD/MM/YYYY HH24:MI'),
                       codigo_verificacion, codigo_expira, COALESCE(email_verificado, TRUE)
                FROM usuarios
                WHERE LOWER(correo) = LOWER(%s) AND rol IN ('COLABORADOR', 'EMPLEADO')
                LIMIT 1;
                """,
                (correo,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "No se encontró un colaborador con ese correo."}), 404

            if not row[6]:
                if not row[4] or not hmac.compare_digest(str(row[4]), codigo):
                    return jsonify({"error": "El código de verificación es incorrecto."}), 400
                if row[5] is not None and row[5] < datetime.now():
                    return jsonify({"error": "El código expiró. Reenvía un código nuevo."}), 400
                cur.execute(
                    """
                    UPDATE usuarios
                    SET email_verificado = TRUE,
                        codigo_verificacion = NULL,
                        codigo_expira = NULL
                    WHERE id = %s;
                    """,
                    (row[0],),
                )
    except psycopg2.Error as e:
        return _error_interno("Error al verificar el correo del colaborador", e)

    perfil_colab = {
        "id": row[0],
        "nombre": row[1],
        "correo": row[2],
        "fecha_registro": row[3] or "",
        "email_verificado": True,
    }
    return jsonify({
        "ok": True,
        "empleado": perfil_colab,
        "colaborador": perfil_colab,
    })


@panel_bp.route("/api/usuarios/empleados/reenviar-codigo", methods=["POST"])
@panel_bp.route("/api/usuarios/colaboradores/reenviar-codigo", methods=["POST"])
@_requiere_dueno
def api_reenviar_codigo_empleado():
    data = request.get_json(silent=True) or {}
    correo = (data.get("correo") or "").strip().lower()
    if not correo:
        return jsonify({"error": "Ingresa el correo del colaborador."}), 400

    codigo = _generar_codigo_6()
    expira = datetime.now() + timedelta(minutes=15)

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                SET codigo_verificacion = %s, codigo_expira = %s
                WHERE LOWER(correo) = LOWER(%s) AND rol IN ('COLABORADOR', 'EMPLEADO') AND email_verificado = FALSE
                RETURNING nombre, correo;
                """,
                (codigo, expira, correo),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "No hay un colaborador pendiente de verificación con ese correo."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al reenviar código", e)

    enviado, err_smtp = _enviar_correo(
        row[1],
        "Asissta — Nuevo código de verificación de colaborador",
        f"Hola {row[0]},\n\nTu nuevo código de verificación de cuenta en Asissta es:\n\n{codigo}\n\nVence en 15 minutos.",
        codigo_resaltado=codigo,
    )
    resp = _adjuntar_estado_envio_correo({"ok": True}, enviado, err_smtp, codigo)
    return jsonify(resp)


@panel_bp.route("/api/usuarios/empleados/<int:user_id>", methods=["DELETE"])
@panel_bp.route("/api/usuarios/colaboradores/<int:user_id>", methods=["DELETE"])
@_requiere_dueno
def api_eliminar_empleado(user_id: int):
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM usuarios
                WHERE id = %s AND rol IN ('COLABORADOR', 'EMPLEADO')
                RETURNING id, nombre;
                """,
                (user_id,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Perfil de colaborador no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al eliminar el perfil de colaborador", e)

    return jsonify({"ok": True, "id": row[0], "nombre": row[1]})


# ============================================================
#  API de Logo compartido (Visible en Pedidos y Administración)
# ============================================================

@panel_bp.route("/api/logo", methods=["GET"])
@_requiere_login
def api_obtener_logo_restaurante():
    usuario = session["usuario"]
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(logo_url, ''),
                       COALESCE(logo_pos_x, 50),
                       COALESCE(logo_pos_y, 50),
                       COALESCE(logo_zoom, 100)
                FROM usuarios
                WHERE id = %s;
                """,
                (usuario["id"],),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar el logo", e)

    if not row:
        return jsonify({"logo_url": "", "logo_pos_x": 50, "logo_pos_y": 50, "logo_zoom": 100})

    return jsonify({
        "logo_url": row[0],
        "logo_pos_x": int(row[1]),
        "logo_pos_y": int(row[2]),
        "logo_zoom": int(row[3]),
    })


# ============================================================
#  API de Preferencias de Interfaz (Tema de color + Accesibilidad)
# ============================================================

TEMAS_VALIDOS = ("asissta", "oscuro", "terracota", "esmeralda", "violeta")
ACCESIBILIDAD_DEFAULT = {
    "font_scale": "normal",
    "high_contrast": False,
    "reduce_motion": False,
    "dyslexia_font": False,
    "focus_highlight": False,
}


def _normalizar_accesibilidad(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    scale = str(raw.get("font_scale") or "normal").strip().lower()
    if scale not in ("normal", "grande", "muy_grande"):
        scale = "normal"
    return {
        "font_scale": scale,
        "high_contrast": bool(raw.get("high_contrast", False)),
        "reduce_motion": bool(raw.get("reduce_motion", False)),
        "dyslexia_font": bool(raw.get("dyslexia_font", False)),
        "focus_highlight": bool(raw.get("focus_highlight", False)),
    }


@panel_bp.route("/api/preferencias", methods=["GET"])
@_requiere_login
def api_obtener_preferencias():
    uid = session["usuario"]["id"]
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(tema_color, 'asissta'), COALESCE(accesibilidad_json, '{}')
                FROM usuarios
                WHERE id = %s;
                """,
                (uid,),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar preferencias", e)

    if not row:
        return jsonify({"tema_color": "asissta", "accesibilidad": dict(ACCESIBILIDAD_DEFAULT)})

    tema = row[0] if row[0] in TEMAS_VALIDOS else "asissta"
    return jsonify({
        "tema_color": tema,
        "accesibilidad": _normalizar_accesibilidad(row[1]),
    })


@panel_bp.route("/api/preferencias", methods=["PUT"])
@_requiere_login
def api_guardar_preferencias():
    uid = session["usuario"]["id"]
    data = request.get_json(silent=True) or {}

    tema = (data.get("tema_color") or "asissta").strip().lower()
    if tema not in TEMAS_VALIDOS:
        return jsonify({
            "error": f"Tema inválido. Opciones permitidas: {', '.join(TEMAS_VALIDOS)}."
        }), 400

    acc = _normalizar_accesibilidad(data.get("accesibilidad"))

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                SET tema_color = %s,
                    accesibilidad_json = %s
                WHERE id = %s
                RETURNING tema_color, accesibilidad_json;
                """,
                (tema, json.dumps(acc), uid),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Usuario no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al guardar preferencias", e)

    return jsonify({
        "ok": True,
        "tema_color": row[0],
        "accesibilidad": _normalizar_accesibilidad(row[1]),
    })


# ============================================================
#  API de Perfil de Usuario (Nombre, Foto y Contraseña — Admin y Colaborador)
# ============================================================

@panel_bp.route("/api/perfil", methods=["GET"])
@_requiere_login
def api_obtener_perfil():
    uid = session["usuario"]["id"]
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nombre, correo, rol,
                       COALESCE(logo_url, ''),
                       COALESCE(logo_pos_x, 50),
                       COALESCE(logo_pos_y, 50),
                       COALESCE(logo_zoom, 100)
                FROM usuarios
                WHERE id = %s;
                """,
                (uid,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Usuario no encontrado."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al consultar el perfil", e)

    return jsonify({
        "perfil": {
            "id": row[0],
            "nombre": row[1],
            "correo": row[2],
            "rol": _normalizar_rol(row[3]),
            "logo_url": row[4],
            "logo_pos_x": int(row[5]),
            "logo_pos_y": int(row[6]),
            "logo_zoom": int(row[7]),
        }
    })


@panel_bp.route("/api/perfil", methods=["PUT"])
@_requiere_login
def api_actualizar_perfil():
    uid = session["usuario"]["id"]
    data = request.get_json(silent=True) or {}
    nombre = (data.get("nombre") or "").strip()
    logo_presente = "logo_url" in data
    logo_url = (data.get("logo_url") or "").strip() if logo_presente else None
    password_actual = data.get("password_actual") or ""
    password_nueva = data.get("password_nueva") or ""

    def _clamp(val, lo, hi, default):
        try:
            return max(lo, min(hi, int(val)))
        except (TypeError, ValueError):
            return default

    if not nombre:
        return jsonify({"error": "El nombre no puede quedar vacío."}), 400

    if logo_url and len(logo_url) > 3_000_000:
        return jsonify({"error": "La imagen del logo es demasiado grande."}), 400
    if logo_presente and not _validar_logo_url(logo_url or ""):
        return jsonify({"error": "Formato de imagen de perfil no permitido."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT password_hash, COALESCE(logo_url, ''),
                       COALESCE(logo_pos_x, 50), COALESCE(logo_pos_y, 50), COALESCE(logo_zoom, 100)
                FROM usuarios
                WHERE id = %s;
                """,
                (uid,),
            )
            actual = cur.fetchone()
            if not actual:
                return jsonify({"error": "Usuario no encontrado."}), 404

            nuevo_hash = actual[0]
            if password_nueva:
                if len(password_nueva) < 6:
                    return jsonify({"error": "La nueva contraseña debe tener al menos 6 caracteres."}), 400
                if not password_actual or not check_password_hash(actual[0], password_actual):
                    return jsonify({"error": "La contraseña actual es incorrecta."}), 400
                nuevo_hash = generate_password_hash(password_nueva)

            logo_final = logo_url if logo_presente else actual[1]
            pos_x = _clamp(data.get("logo_pos_x"), 0, 100, int(actual[2])) if "logo_pos_x" in data else int(actual[2])
            pos_y = _clamp(data.get("logo_pos_y"), 0, 100, int(actual[3])) if "logo_pos_y" in data else int(actual[3])
            zoom = _clamp(data.get("logo_zoom"), 100, 250, int(actual[4])) if "logo_zoom" in data else int(actual[4])

            cur.execute(
                """
                UPDATE usuarios
                SET nombre = %s,
                    logo_url = %s,
                    logo_pos_x = %s,
                    logo_pos_y = %s,
                    logo_zoom = %s,
                    password_hash = %s
                WHERE id = %s
                RETURNING id, nombre, correo, rol, COALESCE(logo_url, ''), logo_pos_x, logo_pos_y, logo_zoom;
                """,
                (nombre, logo_final or None, pos_x, pos_y, zoom, nuevo_hash, uid),
            )
            row = cur.fetchone()
    except psycopg2.Error as e:
        return _error_interno("Error al actualizar el perfil", e)

    session["usuario"] = {
        "id": row[0],
        "nombre": row[1],
        "correo": row[2],
        "rol": _normalizar_rol(row[3]),
    }

    return jsonify({
        "ok": True,
        "perfil": {
            "id": row[0],
            "nombre": row[1],
            "correo": row[2],
            "rol": _normalizar_rol(row[3]),
            "logo_url": row[4],
            "logo_pos_x": int(row[5]),
            "logo_pos_y": int(row[6]),
            "logo_zoom": int(row[7]),
        },
    })


@panel_bp.route("/api/perfil/eliminar/solicitar-codigo", methods=["POST"])
@_requiere_dueno
def api_solicitar_codigo_eliminar_cuenta():
    """Paso 1 para eliminar una cuenta de Administrador:
    valida la contraseña actual y envía un código de autenticación de 6 dígitos al correo."""
    if not _verificar_rate_limit("admin_delete_req", max_intentos=8, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos. Espera unos minutos e intenta de nuevo."}), 429

    uid = session["usuario"]["id"]
    data = request.get_json(silent=True) or {}
    password = data.get("password") or ""
    es_reenvio = bool(data.get("resend"))

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nombre, correo, password_hash, rol, delete_codigo
                FROM usuarios
                WHERE id = %s AND rol IN ('ADMINISTRADOR', 'DUENO')
                LIMIT 1;
                """,
                (uid,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Solo una cuenta de Administrador puede eliminarse desde esta opción."}), 403

            if es_reenvio:
                if session.get("delete_account_verified_uid") != uid or not row[5]:
                    return jsonify({"error": "Primero confirma tu contraseña actual para solicitar el código."}), 400
            else:
                if not password:
                    return jsonify({"error": "Ingresa tu contraseña actual para continuar."}), 400
                if not check_password_hash(row[3], password):
                    return jsonify({"error": "La contraseña actual es incorrecta."}), 401

            codigo = _generar_codigo_6()
            expira = datetime.now() + timedelta(minutes=15)
            cur.execute(
                """
                UPDATE usuarios
                SET delete_codigo = %s,
                    delete_expira = %s
                WHERE id = %s;
                """,
                (codigo, expira, uid),
            )
    except psycopg2.Error as e:
        return _error_interno("Error al preparar la eliminación de cuenta", e)

    session["delete_account_verified_uid"] = uid

    enviado, err_smtp = _enviar_correo(
        row[2],
        "Asissta — Código de confirmación para eliminar tu cuenta",
        (
            f"Hola {row[1]},\n\n"
            "Recibimos una solicitud para eliminar permanentemente tu cuenta de Administrador en Asissta.\n"
            "Para confirmar esta acción, ingresa el siguiente código de autenticación:\n\n"
            f"{codigo}\n\n"
            "Este código vence en 15 minutos. Si no solicitaste eliminar tu cuenta, cambia tu contraseña de inmediato."
        ),
        codigo_resaltado=codigo,
    )

    resp = _adjuntar_estado_envio_correo(
        {
            "ok": True,
            "correo": row[2],
        },
        enviado,
        err_smtp,
        codigo,
    )
    return jsonify(resp)


@panel_bp.route("/api/perfil/eliminar/confirmar", methods=["POST"])
@_requiere_dueno
def api_confirmar_eliminar_cuenta():
    """Paso 2 para eliminar una cuenta de Administrador:
    valida el código enviado al correo, elimina la cuenta y cierra la sesión."""
    if not _verificar_rate_limit("admin_delete_confirm", max_intentos=8, ventana_seg=300):
        return jsonify({"error": "Demasiados intentos de verificación. Espera unos minutos."}), 429

    uid = session["usuario"]["id"]
    if session.get("delete_account_verified_uid") != uid:
        return jsonify({"error": "Primero debes confirmar tu contraseña actual."}), 403

    data = request.get_json(silent=True) or {}
    codigo = (data.get("codigo") or "").strip()
    if len(codigo) < 6:
        return jsonify({"error": "Ingresa el código de 6 dígitos enviado a tu correo."}), 400

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, rol, delete_codigo, delete_expira
                FROM usuarios
                WHERE id = %s AND rol IN ('ADMINISTRADOR', 'DUENO')
                LIMIT 1;
                """,
                (uid,),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Solo una cuenta de Administrador puede eliminarse desde esta opción."}), 403

            if not row[2] or not hmac.compare_digest(str(row[2]), codigo):
                return jsonify({"error": "El código de autenticación es incorrecto."}), 400
            if row[3] is not None and row[3] < datetime.now():
                return jsonify({"error": "El código expiró. Solicita un código nuevo."}), 400

            cur.execute(
                """
                DELETE FROM usuarios
                WHERE id = %s AND rol IN ('ADMINISTRADOR', 'DUENO')
                RETURNING id;
                """,
                (uid,),
            )
            borrado = cur.fetchone()
            if not borrado:
                return jsonify({"error": "No se pudo eliminar la cuenta."}), 404
    except psycopg2.Error as e:
        return _error_interno("Error al eliminar la cuenta", e)

    session.clear()
    return jsonify({"ok": True, "redirect": "/login"})


@panel_bp.route("/api/perfil/eliminar/cancelar", methods=["POST"])
@_requiere_dueno
def api_cancelar_eliminar_cuenta():
    """Invalida cualquier código de eliminación pendiente al cerrar o cancelar el modal."""
    uid = session["usuario"]["id"]
    session.pop("delete_account_verified_uid", None)
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                SET delete_codigo = NULL,
                    delete_expira = NULL
                WHERE id = %s;
                """,
                (uid,),
            )
    except psycopg2.Error:
        pass
    return jsonify({"ok": True})


# ============================================================
#  API de Corte de Caja (Exclusivo Dueño)
# ============================================================

@panel_bp.route("/api/corte-caja/resumen", methods=["GET"])
@_requiere_dueno
def api_resumen_corte_caja():
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, tipo_entrega, modalidad_restaurante, COALESCE(total, 0), COALESCE(estado, 'PENDIENTE')
                FROM pedidos
                WHERE corte_id IS NULL;
            """)
            abiertos = cur.fetchall()

            cur.execute("""
                SELECT id, TO_CHAR(fecha_corte, 'DD/MM/YYYY HH24:MI'), usuario_nombre,
                       total_pedidos, total_ventas, total_restaurante, total_domicilio,
                       efectivo_contado, diferencia, COALESCE(notas, '')
                FROM cortes_caja
                ORDER BY id DESC
                LIMIT 50;
            """)
            filas_cortes = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar corte de caja", e)

    term_count = 0
    term_total = 0.0
    term_rest = 0.0
    term_dom = 0.0
    tomados_count = 0
    tomados_total = 0.0
    pendientes_count = 0

    for _pid, tipo, _mod, total_val, est in abiertos:
        est_n = _normalizar_estado_pedido(est)
        if est_n == "CANCELADO":
            continue
        monto = float(total_val or 0)
        tipo_n = (tipo or "RESTAURANTE").strip().upper()
        if est_n == "TERMINADO":
            term_count += 1
            term_total += monto
            if tipo_n == "DOMICILIO":
                term_dom += monto
            else:
                term_rest += monto
        elif est_n == "TOMADO":
            tomados_count += 1
            tomados_total += monto
        else:
            pendientes_count += 1

    cortes = [
        {
            "id": r[0],
            "fecha": r[1] or "",
            "usuario_nombre": r[2],
            "total_pedidos": int(r[3]),
            "total_ventas": round(float(r[4] or 0), 2),
            "total_restaurante": round(float(r[5] or 0), 2),
            "total_domicilio": round(float(r[6] or 0), 2),
            "efectivo_contado": round(float(r[7]), 2) if r[7] is not None else None,
            "diferencia": round(float(r[8] or 0), 2),
            "notas": r[9],
        }
        for r in filas_cortes
    ]

    return jsonify({
        "resumen": {
            "pedidos_terminados": term_count,
            "total_ventas": round(term_total, 2),
            "total_restaurante": round(term_rest, 2),
            "total_domicilio": round(term_dom, 2),
            "pedidos_tomados": tomados_count,
            "total_tomados": round(tomados_total, 2),
            "pedidos_pendientes": pendientes_count,
        },
        "cortes": cortes,
    })


@panel_bp.route("/api/corte-caja", methods=["POST"])
@_requiere_dueno
def api_realizar_corte_caja():
    data = request.get_json(silent=True) or {}
    incluir_tomados = bool(data.get("incluir_tomados"))
    notas = (data.get("notas") or "").strip()
    efectivo_raw = data.get("efectivo_contado")
    efectivo_contado = None
    if efectivo_raw not in (None, ""):
        try:
            efectivo_contado = round(float(efectivo_raw), 2)
            if not math.isfinite(efectivo_contado) or efectivo_contado < 0:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify({"error": "El efectivo contado debe ser un monto válido."}), 400

    usuario = session["usuario"]

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, tipo_entrega, COALESCE(total, 0), COALESCE(estado, 'PENDIENTE')
                FROM pedidos
                WHERE corte_id IS NULL;
            """)
            filas = cur.fetchall()

            ids_corte = []
            total_ventas = 0.0
            total_rest = 0.0
            total_dom = 0.0
            for pid, tipo, total_val, est in filas:
                est_n = _normalizar_estado_pedido(est)
                if est_n == "TERMINADO" or (incluir_tomados and est_n == "TOMADO"):
                    monto = float(total_val or 0)
                    ids_corte.append(pid)
                    total_ventas += monto
                    if (tipo or "").strip().upper() == "DOMICILIO":
                        total_dom += monto
                    else:
                        total_rest += monto

            if not ids_corte:
                return jsonify({
                    "error": "No hay pedidos terminados pendientes para realizar el corte de caja."
                }), 400

            total_ventas = round(total_ventas, 2)
            total_rest = round(total_rest, 2)
            total_dom = round(total_dom, 2)
            diferencia = round(efectivo_contado - total_ventas, 2) if efectivo_contado is not None else 0.0

            cur.execute(
                """
                INSERT INTO cortes_caja (
                    usuario_id, usuario_nombre, total_pedidos, total_ventas,
                    total_restaurante, total_domicilio, efectivo_contado, diferencia, notas
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, TO_CHAR(fecha_corte, 'DD/MM/YYYY HH24:MI');
                """,
                (
                    usuario["id"],
                    usuario["nombre"],
                    len(ids_corte),
                    total_ventas,
                    total_rest,
                    total_dom,
                    efectivo_contado,
                    diferencia,
                    notas or None,
                ),
            )
            corte_id, fecha_corte = cur.fetchone()

            cur.execute(
                """
                UPDATE pedidos
                SET corte_id = %s, estado = 'TERMINADO'
                WHERE id = ANY(%s);
                """,
                (corte_id, ids_corte),
            )
    except psycopg2.Error as e:
        return _error_interno("Error al realizar el corte de caja", e)

    return jsonify({
        "ok": True,
        "corte": {
            "id": corte_id,
            "fecha": fecha_corte or "",
            "usuario_nombre": usuario["nombre"],
            "total_pedidos": len(ids_corte),
            "total_ventas": total_ventas,
            "total_restaurante": total_rest,
            "total_domicilio": total_dom,
            "efectivo_contado": efectivo_contado,
            "diferencia": diferencia,
            "notas": notas,
        },
    }), 201


# ============================================================
#  API de Historial de Ventas (Exclusivo Dueño)
# ============================================================

@panel_bp.route("/api/ventas", methods=["GET"])
@_requiere_dueno
def api_historial_ventas():
    desde = (request.args.get("desde") or "").strip()
    hasta = (request.args.get("hasta") or "").strip()
    tipo_filtro = (request.args.get("tipo") or "TODOS").strip().upper()
    estado_filtro = (request.args.get("estado") or "TODOS").strip().upper()

    condiciones = []
    params = []
    if desde:
        try:
            datetime.strptime(desde, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "La fecha 'desde' debe tener formato YYYY-MM-DD."}), 400
        condiciones.append("DATE(p.fecha) >= %s")
        params.append(desde)
    if hasta:
        try:
            datetime.strptime(hasta, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "La fecha 'hasta' debe tener formato YYYY-MM-DD."}), 400
        condiciones.append("DATE(p.fecha) <= %s")
        params.append(hasta)
    if tipo_filtro in ("RESTAURANTE", "DOMICILIO"):
        condiciones.append("UPPER(p.tipo_entrega) = %s")
        params.append(tipo_filtro)

    where_sql = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""

    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    p.id,
                    TO_CHAR(p.fecha, 'DD/MM/YYYY HH24:MI') AS fecha_fmt,
                    p.tipo_entrega,
                    p.modalidad_restaurante,
                    COALESCE(p.total, 0) AS total,
                    COALESCE(p.estado, 'PENDIENTE') AS estado,
                    p.corte_id,
                    COALESCE(c_ped.nombre, c_dom.nombre, 'Cliente Telefónico') AS cliente_nombre,
                    COALESCE(c_ped.telefono, c_dom.telefono, 'Sin teléfono') AS cliente_telefono
                FROM pedidos p
                LEFT JOIN clientes c_ped ON c_ped.id = p.cliente_id
                LEFT JOIN envios_domicilio ed ON ed.pedido_id = p.id
                LEFT JOIN clientes c_dom ON c_dom.id = ed.cliente_id
                {where_sql}
                ORDER BY p.id DESC;
                """,
                tuple(params),
            )
            filas = cur.fetchall()

            cur.execute("""
                SELECT dp.pedido_id, dp.cantidad, COALESCE(pr.nombre, 'Producto #' || dp.producto_id), dp.precio_unitario
                FROM detalle_pedido dp
                LEFT JOIN productos pr ON pr.id = dp.producto_id
                ORDER BY dp.id ASC;
            """)
            detalles = cur.fetchall()
    except psycopg2.Error as e:
        return _error_interno("Error al consultar historial de ventas", e)

    items_map = {}
    for pid, qty, pname, punit in detalles:
        sub = round(float(qty) * float(punit), 2)
        items_map.setdefault(pid, []).append({
            "qty": int(qty),
            "name": pname,
            "price": sub,
        })

    ventas = []
    ventas_efectivas = 0
    total_vendido = 0.0
    total_rest = 0.0
    total_dom = 0.0
    conteo_prods = {}

    for row in filas:
        pid, fecha_fmt, tipo_e, mod_r, total_db, est, corte_id, cli_nom, cli_tel = row
        est_norm = _normalizar_estado_pedido(est)
        if estado_filtro in ("PENDIENTE", "TOMADO", "TERMINADO", "CANCELADO") and est_norm != estado_filtro:
            continue

        items = items_map.get(pid, [])
        suma_items = round(sum(i["price"] for i in items), 2)
        monto = round(float(total_db) if float(total_db) > 0 else suma_items, 2)
        tipo_norm = (tipo_e or "RESTAURANTE").strip().upper()
        mod_norm = _normalizar_modalidad_restaurante(tipo_norm, mod_r)

        if est_norm != "CANCELADO":
            ventas_efectivas += 1
            total_vendido += monto
            if tipo_norm == "DOMICILIO":
                total_dom += monto
            else:
                total_rest += monto

            for it in items:
                acc = conteo_prods.setdefault(it["name"], {"nombre": it["name"], "cantidad": 0, "ingresos": 0.0})
                acc["cantidad"] += it["qty"]
                acc["ingresos"] = round(acc["ingresos"] + it["price"], 2)

        ventas.append({
            "id": str(pid),
            "fecha": fecha_fmt or "",
            "customer": cli_nom,
            "phone": cli_tel,
            "type": tipo_norm,
            "restaurant_mode": mod_norm,
            "status": est_norm,
            "total": monto,
            "corte_id": corte_id,
            "items": items,
        })

    top_productos = sorted(conteo_prods.values(), key=lambda x: (-x["cantidad"], -x["ingresos"]))[:5]
    return jsonify({
        "resumen": {
            "total_vendido": round(total_vendido, 2),
            "total_pedidos": len(ventas),
            "ticket_promedio": round(total_vendido / ventas_efectivas, 2) if ventas_efectivas > 0 else 0.0,
            "total_restaurante": round(total_rest, 2),
            "total_domicilio": round(total_dom, 2),
            "top_productos": top_productos,
        },
        "ventas": ventas,
    })
