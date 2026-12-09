"""Prueba rápida de envío real de código de verificación vía SMTP (Gmail u otro proveedor).

Uso:
    .\\asistente-voz\\Scripts\\python.exe asistente-voz\\probar_correo.py destino@gmail.com
"""

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import panel_web  # noqa: E402


def main() -> int:
    host, port, user, password, remitente = panel_web._leer_config_smtp()
    destino = sys.argv[1].strip() if len(sys.argv) > 1 else user

    if not host or not user or not password:
        print("Faltan datos SMTP en .env:")
        print(f"  SMTP_HOST     = {host or '(vacío)'}")
        print(f"  SMTP_PORT     = {port}")
        print(f"  SMTP_USER     = {user or '(vacío)'}")
        print(f"  SMTP_PASSWORD = {'(configurada)' if password else '(vacía)'}")
        print("\nPasos para Gmail:")
        print("  1. Activa la Verificación en 2 pasos en tu cuenta de Google.")
        print("  2. Crea una Contraseña de aplicación (16 caracteres) en https://myaccount.google.com/apppasswords")
        print("  3. Pon SMTP_USER=tu_correo@gmail.com y SMTP_PASSWORD=xxxx xxxx xxxx xxxx en .env")
        return 1

    if not destino:
        print("Indica el correo destino: python asistente-voz/probar_correo.py destino@gmail.com")
        return 1

    codigo = panel_web._generar_codigo_6()
    print(f"Enviando correo de prueba a {destino} desde {remitente} vía {host}:{port}...")
    ok, err = panel_web._enviar_correo(
        destino,
        "Asissta — Prueba de código de verificación",
        f"Hola,\n\nEste es un correo de prueba de Asissta.\nTu código de verificación de ejemplo es:\n\n{codigo}\n\nSi recibiste este mensaje, el envío por correo ya funciona correctamente.",
        codigo_resaltado=codigo,
    )
    if ok:
        print(f"OK: Correo enviado correctamente a {destino}. Revisa tu bandeja de entrada (o Spam).")
        return 0

    print(f"ERROR: No se pudo enviar el correo: {err}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
