"""Envío de correo: códigos de verificación y recordatorios de devolución.

Si no hay servidor de correo configurado (variables SMTP_*), nada se envía: el
mensaje se escribe en la consola. Eso permite probar todo localmente sin cuenta
de correo, pero en internet conviene configurar el SMTP.
"""

import os
import smtplib
from email.message import EmailMessage


def configurado():
    return all(os.environ.get(v) for v in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def remitente():
    return os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", "")


def enviar(destino, asunto, cuerpo):
    """Devuelve True si el correo salió de verdad."""
    if not configurado():
        print(f"[correo no configurado] para {destino}: {asunto}\n{cuerpo}", flush=True)
        return False

    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje["From"] = remitente()
    mensaje["To"] = destino
    mensaje.set_content(cuerpo)

    host = os.environ["SMTP_HOST"]
    puerto = int(os.environ.get("SMTP_PORT", "587"))
    usuario = os.environ["SMTP_USER"]
    clave = os.environ["SMTP_PASSWORD"]

    try:
        if puerto == 465:
            with smtplib.SMTP_SSL(host, puerto, timeout=20) as s:
                s.login(usuario, clave)
                s.send_message(mensaje)
        else:
            with smtplib.SMTP(host, puerto, timeout=20) as s:
                s.starttls()
                s.login(usuario, clave)
                s.send_message(mensaje)
        return True
    except Exception as e:
        # No dejamos que un problema de correo tumbe la aplicación (error 500).
        # Se registra el motivo real en la consola y se devuelve False para que
        # el sitio muestre el código en pantalla como respaldo.
        print(f"[correo] no se pudo enviar a {destino}: {e}", flush=True)
        return False


def enviar_codigo(destino, codigo, minutos):
    return enviar(
        destino,
        f"Código {codigo} — Préstamo de libros",
        f"Tu código para tomar prestado un libro es: {codigo}\n\n"
        f"Vence en {minutos} minutos. Si no lo pediste, ignora este mensaje.\n",
    )


def enviar_recordatorio(destino, nombre, titulo, fecha_limite, dias, sitio, enlace):
    """Aviso de que un libro está por vencer, se vence hoy o ya venció."""
    if dias > 0:
        asunto = f"Faltan {dias} días para devolver «{titulo}»"
        entrada = f"Te quedan {dias} días con el libro «{titulo}»."
    elif dias == 0:
        asunto = f"Hoy vence «{titulo}»"
        entrada = f"Hoy es el último día para devolver «{titulo}»."
    else:
        atraso = abs(dias)
        asunto = f"«{titulo}» tiene {atraso} días de atraso"
        entrada = (
            f"El libro «{titulo}» se debía devolver hace {atraso} "
            f"día{'s' if atraso != 1 else ''}."
        )

    cuerpo = (
        f"Hola {nombre}:\n\n"
        f"{entrada}\n"
        f"Fecha de entrega: {fecha_limite}.\n\n"
        f"Cuando lo devuelvas, regístralo aquí: {enlace}\n\n"
        f"— {sitio}\n"
    )
    return enviar(destino, asunto, cuerpo)
