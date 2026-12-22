"""Registro de lo que hace la app: un archivo junto a la base de datos (que rota solo,
no crece sin límite) y la consola. Se ve también en la web, en /registro."""
import logging
import logging.handlers
import os
import sys

log = logging.getLogger("cdtracker")
MAX_BYTES = 1_000_000
COPIAS = 3
FICHEROS_OBJETIVO = 4096   # límite de ficheros abiertos que se pide al sistema (suele ser 1024)


class FormatoColor(logging.Formatter):
    """Avisos y errores (con su detalle) en rojo en la consola. El archivo va sin colores."""

    def format(self, record):
        texto = super().format(record)
        return f"\033[31m{texto}\033[0m" if record.levelno >= logging.WARNING else texto


def _con_color():
    """CDTRACKER_COLOR=1 fuerza el color y =0 lo quita; si no, solo en una terminal."""
    forzar = os.environ.get("CDTRACKER_COLOR")
    return forzar == "1" if forzar in ("0", "1") else sys.stdout.isatty()


def iniciar(ruta):
    """Empieza a registrar en el archivo y en la consola. Se puede llamar más de una vez."""
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    log.propagate = False
    formato = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    consola = logging.StreamHandler(sys.stdout)
    consola.setFormatter(FormatoColor(formato._fmt, formato.datefmt) if _con_color() else formato)
    log.addHandler(consola)
    try:
        archivo = logging.handlers.RotatingFileHandler(ruta, maxBytes=MAX_BYTES, backupCount=COPIAS, encoding="utf-8")
    except OSError as e:   # carpeta de solo lectura...: se sigue solo con la consola
        log.warning("No se puede escribir el registro en %s: %s", ruta, e)
        return
    archivo.setFormatter(formato)
    log.addHandler(archivo)


def ultimas_lineas(ruta, n=300):
    """Las últimas n líneas del registro (más recientes al final)."""
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []


def ficheros_abiertos():
    """(abiertos, límite) de este proceso, o None si el sistema no lo dice (solo Linux)."""
    try:
        import resource
        return len(os.listdir("/proc/self/fd")), resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except (ImportError, OSError):
        return None


def subir_limite_ficheros(objetivo=FICHEROS_OBJETIVO):
    """Pide al sistema poder abrir más ficheros a la vez (cada conexión a una tienda cuenta).
    Devuelve el límite que queda, o None si no se puede consultar."""
    try:
        import resource
        blando, duro = resource.getrlimit(resource.RLIMIT_NOFILE)
        tope = duro if duro != resource.RLIM_INFINITY else objetivo
        if blando < min(objetivo, tope):
            resource.setrlimit(resource.RLIMIT_NOFILE, (min(objetivo, tope), duro))
            blando = min(objetivo, tope)
        return blando
    except (ImportError, ValueError, OSError):
        return None
