"""Copias de seguridad de la base de datos: una al día, y se guardan las últimas.

Llevan los discos, los precios con su historial y los ajustes. No llevan los inventarios de
Discogs (ocupan casi todo y se vuelven a descargar solos), ni las portadas, ni el token.
Para restaurar una: parar CD Tracker, copiarla encima de cdtracker.db y arrancarlo."""
import os
import re
import sqlite3
from datetime import date
from pathlib import Path

import db
import registro

GUARDAR = 7          # copias que se conservan (una por día)
_NOMBRE = re.compile(r"cdtracker-\d{4}-\d\d-\d\d\.db")


def carpeta():
    """Dónde van: CDTRACKER_COPIAS o, por defecto, «copias» junto a la base de datos."""
    return Path(os.environ.get("CDTRACKER_COPIAS") or db.DB_PATH.parent / "copias")


def existentes():
    """Las copias que hay, de la más antigua a la más reciente. Solo cuentan los archivos con
    el nombre que pone hacer(): cualquier otro que haya en la carpeta no se toca nunca."""
    try:
        return sorted(f for f in carpeta().iterdir() if _NOMBRE.fullmatch(f.name))
    except OSError:
        return []


def hacer():
    """Hace la copia de hoy (sustituye a la que hubiera) y borra las que sobran. Devuelve su ruta,
    o None si no hay nada que copiar: una lista vacía no debe ir echando a las copias buenas."""
    if not db.DB_PATH.exists():
        return None
    destino = carpeta() / f"cdtracker-{date.today().isoformat()}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")   # si algo falla a medias, la copia anterior sigue entera
    temporal.unlink(missing_ok=True)
    origen = copia = None
    try:
        origen = sqlite3.connect(db.DB_PATH, timeout=30)
        copia = sqlite3.connect(temporal)
        origen.backup(copia)                 # coherente aunque se esté guardando algo a la vez
        tablas = {r[0] for r in copia.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "discos" not in tablas or not copia.execute("SELECT count(*) FROM discos").fetchone()[0]:
            return None
        if "inventarios" in tablas:
            copia.execute("DELETE FROM inventarios")
            copia.commit()
            copia.execute("VACUUM")
        estado = copia.execute("PRAGMA integrity_check").fetchone()[0]
        if estado != "ok":
            raise sqlite3.DatabaseError(f"la copia no está bien: {estado}")
        copia.close()
        temporal.replace(destino)
    finally:
        for con in (origen, copia):
            if con:
                con.close()
        temporal.unlink(missing_ok=True)
    for vieja in existentes()[:-GUARDAR]:
        vieja.unlink(missing_ok=True)
    return destino


def hacer_y_registrar():
    """hacer(), sin que un fallo (carpeta sin permiso, disco lleno…) pare la app: va al registro."""
    try:
        ruta = hacer()
        if ruta:
            registro.log.info("Copia de seguridad guardada: %s (%s MB)", ruta,
                              f"{ruta.stat().st_size / 1e6:.1f}".replace(".", ","))
    except Exception as e:
        registro.log.error("No se pudo hacer la copia de seguridad en %s: %s", carpeta(), e)


def al_arrancar():
    """Si aún no hay copia de hoy, la hace antes de tocar la base: al estrenar versión queda
    guardado cómo estaba, y quien no lo tiene siempre encendido también tiene copias."""
    if not any(f.stem.endswith(date.today().isoformat()) for f in existentes()):
        hacer_y_registrar()
