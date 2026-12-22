"""Inventarios de CD de los vendedores de Discogs pequeños, guardados en la base de datos
para buscar en ellos sin gastar peticiones (ver tiendas/discogs.py)."""
import json
import time

import db


def fecha(vendedor):
    """Cuándo se miró el vendedor (segundos desde 1970), o None si nunca."""
    con = db.conectar()
    try:
        fila = con.execute("SELECT descargado FROM inventarios WHERE vendedor=?", (vendedor,)).fetchone()
    finally:
        con.close()
    return fila["descargado"] if fila else None


def tiene_copia(vendedor):
    """True si hay una copia guardada del inventario (no solo la nota de que no se guarda)."""
    con = db.conectar()
    try:
        fila = con.execute("SELECT datos IS NOT NULL AS hay FROM inventarios WHERE vendedor=?", (vendedor,)).fetchone()
    finally:
        con.close()
    return bool(fila and fila["hay"])


def leer(vendedor):
    """(descargado, n_items, artículos) o None. Artículos es None si el vendedor no se guarda."""
    con = db.conectar()
    try:
        fila = con.execute("SELECT descargado, n_items, datos FROM inventarios WHERE vendedor=?", (vendedor,)).fetchone()
    finally:
        con.close()
    if not fila:
        return None
    return fila["descargado"], fila["n_items"], json.loads(fila["datos"]) if fila["datos"] is not None else None


def guardar(vendedor, n_items, articulos=None, ahora=None):
    """Guarda (o sustituye) el inventario. articulos=None apunta que el vendedor no se guarda."""
    datos = None if articulos is None else json.dumps(articulos, ensure_ascii=False, separators=(",", ":"))
    con = db.conectar()
    try:
        con.execute("INSERT OR REPLACE INTO inventarios(vendedor, descargado, n_items, datos) VALUES (?,?,?,?)",
                    (vendedor, time.time() if ahora is None else ahora, n_items, datos))
        con.commit()
    finally:
        con.close()
