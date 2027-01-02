"""Mensajes por Telegram: lo mínimo de su API de bots para mandarle un texto al dueño de la lista.

Hace falta un bot propio (gratis, se crea escribiendo a @BotFather) y su token en telegram_token.txt,
junto a la base de datos. El chat se enlaza una vez desde la web (/telegram): el bot solo acepta a
quien le manda el código de esa página, así nadie más que lo encuentre recibe los mensajes."""
import hashlib
import json
import time
import urllib.error
import urllib.request

import db

API = "https://api.telegram.org"
MAX_TEXTO = 4000                     # Telegram admite 4096 caracteres por mensaje
REINTENTOS = (10, 60, 300, 900)      # segundos, si falla la red o Telegram
SIN_ARREGLO = (400, 401, 403, 404)   # token malo, bot bloqueado…: repetirlo no sirve de nada


class ErrorTelegram(Exception):
    def __init__(self, mensaje, codigo=None, esperar=0):
        super().__init__(mensaje)
        self.codigo, self.esperar = codigo, esperar


def ruta_token():
    return db.DB_PATH.with_name("telegram_token.txt")


def token():
    try:
        return ruta_token().read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _llamar(metodo, **datos):
    """Una petición a la API. Los errores nunca llevan la dirección, que incluye el token."""
    clave = token()
    if not clave:
        raise ErrorTelegram(f"no hay token en {ruta_token()}", 401)
    if not all(33 <= ord(c) < 127 and c not in "/?#" for c in clave):
        raise ErrorTelegram(f"{ruta_token().name} debe llevar solo el token, en una línea", 401)
    pedido = urllib.request.Request(f"{API}/bot{clave}/{metodo}", json.dumps(datos).encode("utf-8"),
                                    {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=20) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        try:
            cuerpo = json.load(e)
        except ValueError:
            cuerpo = {}
        texto = {401: "Telegram no acepta el token", 404: "Telegram no acepta el token",
                 403: "el bot no puede escribirte (¿lo has bloqueado?)"}.get(
                     e.code, f"Telegram respondió {e.code} {cuerpo.get('description', '')}".strip())
        raise ErrorTelegram(texto, e.code, (cuerpo.get("parameters") or {}).get("retry_after", 0)) from None
    except (OSError, ValueError, KeyError) as e:
        raise ErrorTelegram(f"no se pudo hablar con Telegram ({type(e).__name__})") from None


def _bot_id():
    return token().partition(":")[0]


def codigo():
    """El que hay que mandarle al bot para enlazar el chat. Sale del token: no hay que guardarlo."""
    return hashlib.sha256(f"cdtracker {token()}".encode()).hexdigest()[:20]


def nombre_bot():
    return _llamar("getMe")["username"]


def enlazado(con):
    """El chat enlazado (chat, nombre, hasta), o None. Si se cambia de bot, hay que volver a enlazarlo."""
    if not token():
        return None
    return con.execute("SELECT chat, nombre, hasta FROM telegram WHERE bot=?", (_bot_id(),)).fetchone()


def enlazar(con, hasta):
    """Busca entre lo que ha recibido el bot el mensaje con el código y guarda ese chat.
    hasta: desde cuándo contará los cambios el primer mensaje. Devuelve el nombre, o None si no ha llegado."""
    for u in reversed(_llamar("getUpdates", offset=-100, timeout=0)):
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") == "private" and codigo() in (m.get("text") or "").split():
            nombre = chat.get("first_name") or chat.get("username") or "tu cuenta"
            con.execute("DELETE FROM telegram")
            con.execute("INSERT INTO telegram(bot, chat, nombre, hasta) VALUES (?,?,?,?)",
                        (_bot_id(), str(chat["id"]), nombre, hasta))
            con.commit()
            return nombre
    return None


def desenlazar(con):
    con.execute("DELETE FROM telegram")
    con.commit()


def apuntar_enviado(con, hasta):
    con.execute("UPDATE telegram SET hasta=?", (hasta,))
    con.commit()


def trozos(lineas):
    """Las líneas, repartidas en los mensajes que hagan falta (sin partir ninguna)."""
    salida, actual = [], ""
    for linea in lineas:
        if actual and len(actual) + 1 + len(linea) > MAX_TEXTO:
            salida.append(actual.strip())
            actual = ""
        actual = f"{actual}\n{linea}" if actual else linea
    return [t for t in salida + [actual.strip()] if t]


def enviar(chat, lineas, silencio=False, reintentos=REINTENTOS, dormir=time.sleep):
    """Manda las líneas (en el HTML de Telegram). Si falla, insiste con el trozo que falta: los ya
    enviados no se repiten. Lanza ErrorTelegram si no hay manera."""
    for i, texto in enumerate(trozos(lineas)):
        if i:
            dormir(1)   # Telegram pide no pasar de un mensaje por segundo en cada chat
        for espera in (*reintentos, None):
            try:
                _llamar("sendMessage", chat_id=chat, text=texto, parse_mode="HTML",
                        disable_notification=silencio, link_preview_options={"is_disabled": True})
                break
            except ErrorTelegram as e:
                if espera is None or e.codigo in SIN_ARREGLO:
                    raise
                dormir(max(espera, e.esperar))
