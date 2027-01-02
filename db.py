"""Base de datos SQLite: discos seguidos, ofertas por tienda e historial de precios."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

# Carpeta de datos (base de datos, portadas y token de Discogs). Por defecto, la
# del programa; con CDTRACKER_DATOS se puede poner aparte (p. ej. en Docker).
CARPETA_DATOS = Path(os.environ.get("CDTRACKER_DATOS") or Path(__file__).parent)
DB_PATH = CARPETA_DATOS / "cdtracker.db"

# Nombre antiguo -> nombre nuevo (ver conectar)
TIENDAS_RENOMBRADAS = {
    "Discos Alta Fidelidad": "Alta Fidelidad",
    "Egebotiga": "EGE Botiga",
    "ABODS HCPUNK.COM": "hcpunk.com",
    "Discos Marcapasos": "Marcapasos",
    "Cristina Records": "Cristina Recs",
    "Black Market Records": "Black Market",
    "El Ártico Discos": "El Ártico",
    "CollectorsItems1982": "CI1982",
    "Barcelona City Records": "BCN City Recs",
    "BCNCity Recs": "BCN City Recs",
    "Nakasha Discos": "Nakasha",
    "RecycleRockShop": "Recycle Rock",
    "Sweet Grooves Records": "Sweet Grooves",
    "Lostracks Records": "Lostracks",
    "Better Times Records": "Better Times",
    "HDS Collectors": "HDS Colls.",
    "X4D Records": "X4D Recs",
    "Tremolo Discos": "Tremolo",
    "Revólver Records": "Revólver",
    "Malpais Records": "Malpais Recs",
    "Trivial Records": "Trivial Recs",
    "Rosebud Records": "Rosebud Recs",
    "El Genio Equivocado": "EGE Botiga",
    "Jazz Messengers": "Jazz Msgrs.",
    "Discmedi Blau": "Discmedi",
    "ROTOR discos": "Rotor Discos",
    "Supersonic Discos": "Supersonic",
    "Ultra-Local Records": "Ultra-Local",
    "Wah Wah Records": "Wah Wah",
    "Espai Records": "Espai Recs",
    "Devil Records": "Devil Recs",
    "10000 Records": "10000 Recs",
    "Botxo Records": "Botxo Recs",
    "Elefant Records": "Elefant",
    "La Bomba Records": "La Bomba",
    "MUSICOM": "Musicom",
    "Runaway Records": "Runaway Recs",
    "Crazy Great Records": "Crazy Great",
    "Delta Records": "Delta Recs",
    "8mm Recs": "8mm (Discogs)",
    "BCstore": "BCore (Discogs)",
}
# «8mm Records» ya no va en la lista: era el nombre antiguo del vendedor de Discogs
# «8mm (Discogs)», pero ahora es la tienda con web propia (tiendas/ocho_mm.py). Renombrar
# al conectar le daría a esta tienda las ofertas guardadas del vendedor. En las bases
# antiguas ya no queda nada con ese nombre: conectar() lo renombró cuando tocó.

# Tiendas que ya no están en el programa: al conectar se borra lo que quede guardado
# de ellas (ofertas, con su historial de precios, y las marcas de buscada y apagada),
# para que no sigan saliendo en la web con precios viejos que ya no se actualizan.
# «Liquidator» ya no va en la lista: la tienda volvió como vendedor de Discogs con el
# mismo nombre, y borrarla al conectar tiraría también sus ofertas nuevas.
# «hcpunk.com» era el vendedor de Discogs ABODS: la misma tienda se busca ahora como
# Música Autónoma, con su web propia (hcpunk.com). En bases muy viejas su nombre era
# «ABODS HCPUNK.COM»: el renombrado de arriba lo deja en «hcpunk.com» y aquí se borra.
TIENDAS_ELIMINADAS = {"Liquidator Music", "hcpunk.com"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS discos (
    id              INTEGER PRIMARY KEY,
    artista         TEXT NOT NULL,
    titulo          TEXT NOT NULL,
    precio_objetivo INTEGER,            -- céntimos; aviso si baja de aquí
    creado          TEXT NOT NULL,
    ultima_busqueda TEXT,
    UNIQUE(artista, titulo)
);
-- Último id de disco concedido: sin esto, al borrar el último disco su id se reutiliza y
-- una búsqueda o portada que aún estaba en marcha se le pegaba al disco nuevo.
CREATE TABLE IF NOT EXISTS ids_usados (clave TEXT PRIMARY KEY, ultimo INTEGER NOT NULL);
-- Inventario de CD de los vendedores de Discogs pequeños: se busca aquí, sin pedir nada a Discogs.
-- datos es NULL cuando el vendedor no se guarda (vacío o demasiado grande): se apunta cuándo se miró.
CREATE TABLE IF NOT EXISTS inventarios (vendedor TEXT PRIMARY KEY, descargado REAL NOT NULL,
                                        n_items INTEGER NOT NULL, datos TEXT);
CREATE TABLE IF NOT EXISTS ofertas (
    id          INTEGER PRIMARY KEY,
    disco_id    INTEGER NOT NULL REFERENCES discos(id) ON DELETE CASCADE,
    tienda      TEXT NOT NULL,
    producto_id TEXT NOT NULL,          -- id del producto en la tienda
    nombre      TEXT NOT NULL,
    url         TEXT NOT NULL,
    formato     TEXT,
    sello       TEXT,
    visto       TEXT NOT NULL,          -- última vez que apareció en la tienda
    UNIQUE(disco_id, tienda, producto_id)
);
CREATE TABLE IF NOT EXISTS precios (
    oferta_id INTEGER NOT NULL REFERENCES ofertas(id) ON DELETE CASCADE,
    fecha     TEXT NOT NULL,
    precio    INTEGER NOT NULL,         -- céntimos
    en_stock  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_precios ON precios(oferta_id, fecha);
-- Página de cada artista en Rate Your Music (ver web.resolver_rym). artista: el nombre normalizado;
-- url es NULL si MusicBrainz no la tiene: se apunta cuándo se miró, para no preguntar cada vez.
CREATE TABLE IF NOT EXISTS rym (artista TEXT PRIMARY KEY, url TEXT, mirado TEXT NOT NULL);
-- Cómo va cada tienda (ver salud.py). discos: ids (JSON) de los que encontraba la última vez que fue bien,
-- en fecha; vacias y fallidas: actualizaciones completas seguidas sin encontrar nada o sin responder.
CREATE TABLE IF NOT EXISTS salud_tiendas (tienda TEXT PRIMARY KEY, discos TEXT NOT NULL, fecha TEXT NOT NULL,
                                          vacias INTEGER NOT NULL, fallidas INTEGER NOT NULL);
-- Chat de Telegram enlazado (ver telegram.py), como mucho uno. bot: el id del bot; hasta: hasta cuándo se han
-- contado ya los cambios (los del siguiente mensaje son los de después).
CREATE TABLE IF NOT EXISTS telegram (bot TEXT PRIMARY KEY, chat TEXT NOT NULL, nombre TEXT NOT NULL, hasta TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tiendas_apagadas (   -- tiendas en las que no buscar (se eligen en la web)
    tienda TEXT PRIMARY KEY
);
"""


def ahora():
    return datetime.now().isoformat(timespec="seconds")


def carpeta_portadas():
    """Las portadas se guardan junto a la base de datos, en portadas/<id_disco>.jpg"""
    return Path(DB_PATH).parent / "portadas"


def ruta_portada(disco_id):
    return carpeta_portadas() / f"{int(disco_id)}.jpg"


def conectar():
    # Si la base está ocupada (otra escritura en curso), esperar hasta 30 s antes de dar error
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    # Columnas añadidas después de la primera versión
    columnas = {r["name"] for r in con.execute("PRAGMA table_info(discos)")}
    if "portada_intento" not in columnas:
        con.execute("ALTER TABLE discos ADD COLUMN portada_intento TEXT")   # último intento de buscarla
        con.execute("ALTER TABLE discos ADD COLUMN portada_fuente TEXT")    # de dónde salió
        con.commit()
    if "anio" not in columnas:
        con.execute("ALTER TABLE discos ADD COLUMN anio INTEGER")        # año de la primera edición
        con.execute("ALTER TABLE discos ADD COLUMN anio_intento TEXT")   # último intento de buscarlo
        con.commit()
    if "mbid" not in columnas:
        con.execute("ALTER TABLE discos ADD COLUMN mbid TEXT")   # id del álbum en MusicBrainz (release group)
        con.commit()
    if "sin_resultados" not in columnas:
        # Discos que al buscarlos no dieron ningún resultado: salen de la lista y no
        # se vuelven a buscar; se ven aparte y se pueden volver a añadir.
        con.execute("ALTER TABLE discos ADD COLUMN sin_resultados TEXT")   # fecha en que se apartó
        con.commit()
    if "busqueda_incompleta" not in columnas:
        # Nota con las tiendas que fallaron en la última búsqueda del disco: si la
        # búsqueda no llegó a terminarse, el disco no se puede dar por no encontrado
        # (podría estar en la tienda que falló) y la web lo explica así.
        con.execute("ALTER TABLE discos ADD COLUMN busqueda_incompleta TEXT")
        con.commit()
    if "id_master" not in columnas or "id_release" not in columnas:
        # El enlace al mercado de Discogs del álbum, que se averigua solo (una
        # búsqueda en la API por disco, en segundo plano): si la edición pertenece
        # a un master, su id (id_master) y la portada abre el mercado del álbum,
        # las copias en CD de todas sus ediciones; si la edición no tiene master
        # (muchas sueltas no lo tienen), el id de la edición (id_release) y abre
        # el mercado de esa edición.
        if "id_master" not in columnas:
            con.execute("ALTER TABLE discos ADD COLUMN id_master INTEGER")
        if "id_release" not in columnas:
            con.execute("ALTER TABLE discos ADD COLUMN id_release INTEGER")
        con.commit()
    if "descartada" not in {r["name"] for r in con.execute("PRAGMA table_info(ofertas)")}:
        # Ediciones que no interesan (p. ej. otro disco que coincide por el título):
        # se siguen actualizando, pero no se muestran ni cuentan para el mejor precio.
        con.execute("ALTER TABLE ofertas ADD COLUMN descartada INTEGER NOT NULL DEFAULT 0")
        con.commit()
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='tiendas_buscadas'").fetchone():
        # Tiendas en las que ya se han buscado todos los discos. Al arrancar la web,
        # las que no estén aquí (recién añadidas) se buscan solas. Al crearla se dan
        # por buscadas las que ya tienen algún resultado guardado.
        con.execute("CREATE TABLE tiendas_buscadas (tienda TEXT PRIMARY KEY, fecha TEXT NOT NULL)")
        con.execute("INSERT INTO tiendas_buscadas SELECT tienda, MAX(visto) FROM ofertas GROUP BY tienda")
        con.commit()
    # Tiendas a las que se ha cambiado el nombre: se pasa lo guardado al nombre nuevo
    # (solo si queda algo con el nombre viejo: así no se escribe en cada conexión)
    for tabla in ("ofertas", "tiendas_buscadas", "tiendas_apagadas", "salud_tiendas"):
        viejos = {r[0] for r in con.execute(f"SELECT DISTINCT tienda FROM {tabla}")} & TIENDAS_RENOMBRADAS.keys()
        for viejo in viejos:
            con.execute(f"UPDATE OR IGNORE {tabla} SET tienda=? WHERE tienda=?", (TIENDAS_RENOMBRADAS[viejo], viejo))
            con.execute(f"DELETE FROM {tabla} WHERE tienda=?", (viejo,))
            con.commit()
    # Tiendas eliminadas del programa: se borra todo lo guardado de ellas (los precios
    # se van con las ofertas, por el borrado en cascada de la clave ajena).
    for tabla in ("ofertas", "tiendas_buscadas", "tiendas_apagadas", "salud_tiendas"):
        viejas = tuple(TIENDAS_ELIMINADAS & {r[0] for r in con.execute(f"SELECT DISTINCT tienda FROM {tabla}")})
        if viejas:
            con.execute(f"DELETE FROM {tabla} WHERE tienda IN ({','.join('?' * len(viejas))})", viejas)
            con.commit()
    return con


def tiendas_apagadas(con):
    return {r["tienda"] for r in con.execute("SELECT tienda FROM tiendas_apagadas")}


def apagar_tiendas(con, nombres):
    """Deja apagadas exactamente estas tiendas (las demás, encendidas)."""
    con.execute("DELETE FROM tiendas_apagadas")
    con.executemany("INSERT INTO tiendas_apagadas VALUES (?)", [(n,) for n in nombres])
    con.commit()


def tiendas_buscadas(con):
    return {r["tienda"] for r in con.execute("SELECT tienda FROM tiendas_buscadas")}


def marcar_tiendas_buscadas(con, nombres):
    t = ahora()
    con.executemany("INSERT OR REPLACE INTO tiendas_buscadas VALUES (?,?)", [(n, t) for n in nombres])
    con.commit()


def hay_discos(con):
    return con.execute("SELECT 1 FROM discos LIMIT 1").fetchone() is not None


def existe_disco(con, disco_id):
    return con.execute("SELECT 1 FROM discos WHERE id=?", (disco_id,)).fetchone() is not None


def anadir_disco(con, artista, titulo, precio_objetivo=None, mbid=None, anio=None):
    """Añade el disco (si ya estaba, no lo duplica) y devuelve su id. Si ya estaba,
    rellena mbid y año solo cuando aún no los tenía."""
    artista, titulo = artista.strip(), titulo.strip()
    if not con.execute("SELECT 1 FROM discos WHERE artista=? AND titulo=?", (artista, titulo)).fetchone():
        # id nuevo: mayor que cualquiera dado antes, aunque ese disco ya se haya borrado
        con.execute("INSERT OR IGNORE INTO ids_usados(clave, ultimo) VALUES ('disco', 0)")
        ultimo = con.execute("SELECT ultimo FROM ids_usados WHERE clave='disco'").fetchone()[0]
        nuevo = max(ultimo, con.execute("SELECT COALESCE(MAX(id), 0) FROM discos").fetchone()[0]) + 1
        try:
            con.execute("INSERT INTO discos(id, artista, titulo, precio_objetivo, creado) VALUES (?,?,?,?,?)",
                        (nuevo, artista, titulo, precio_objetivo, ahora()))
            con.execute("UPDATE ids_usados SET ultimo=? WHERE clave='disco'", (nuevo,))
            ruta_portada(nuevo).unlink(missing_ok=True)   # una portada suelta de otro disco no es de este
        except sqlite3.IntegrityError:   # otro proceso lo añadió justo antes
            con.rollback()
    con.execute(
        "UPDATE discos SET mbid=COALESCE(mbid, ?), anio=COALESCE(anio, ?) WHERE artista=? AND titulo=?",
        (mbid, anio, artista, titulo),
    )
    con.commit()
    return con.execute("SELECT id FROM discos WHERE artista=? AND titulo=?", (artista, titulo)).fetchone()["id"]


def apartar_sin_resultados(con, disco_id):
    con.execute("UPDATE discos SET sin_resultados=? WHERE id=?", (ahora(), disco_id))
    con.commit()


def marcar_busqueda_incompleta(con, disco_id, tiendas_fallidas):
    """Deja en el disco un aviso con las tiendas que han fallado en su última
    búsqueda (p. ej. «falló BCore Disc»), para que la web no lo presente como
    «no encontrado en ninguna tienda»: no se llegó a buscar en todas."""
    nombres = list(tiendas_fallidas)
    if not nombres:
        return
    if len(nombres) > 3:
        nombres = nombres[:3] + [f"otros {len(nombres) - 3}"]
    if len(nombres) == 1:
        texto = f"falló {nombres[0]}"
    else:
        texto = "fallaron " + ", ".join(nombres[:-1]) + f" y {nombres[-1]}"
    con.execute("UPDATE discos SET busqueda_incompleta=? WHERE id=?", (texto, disco_id))
    con.commit()


def enlaces_rym(con):
    """{artista normalizado: (url o None, cuándo se miró)}"""
    return {r["artista"]: (r["url"], r["mirado"]) for r in con.execute("SELECT * FROM rym")}


def guardar_rym(con, artista, url):
    con.execute("INSERT OR REPLACE INTO rym VALUES (?,?,?)", (artista, url, ahora()))
    con.commit()


def guardar_master(con, disco_id, id_master):
    """Guarda el master de Discogs del álbum (lo averigua web.resolver_discogs,
    una petición por disco; ver tiendas.discogs.buscar_discogs)."""
    con.execute("UPDATE discos SET id_master=? WHERE id=?", (id_master, disco_id))
    con.commit()


def guardar_release(con, disco_id, id_release):
    """Guarda el id de la edición de Discogs del álbum, para los que no tienen
    master (ver guardar_master): la portada abre el mercado de esa edición."""
    con.execute("UPDATE discos SET id_release=? WHERE id=?", (id_release, disco_id))
    con.commit()


def limpiar_busqueda_incompleta(con, disco_id):
    """Borra el aviso del disco: su búsqueda se ha terminado sin fallos."""
    con.execute("UPDATE discos SET busqueda_incompleta=NULL WHERE id=? AND busqueda_incompleta IS NOT NULL",
                (disco_id,))
    con.commit()


def recuperar_sin_resultados(con, disco_id=None):
    """Vuelve a poner en la lista un disco apartado (o todos, sin disco_id)."""
    if disco_id is None:
        con.execute("UPDATE discos SET sin_resultados=NULL")
    else:
        con.execute("UPDATE discos SET sin_resultados=NULL WHERE id=?", (disco_id,))
    con.commit()


def discos_sin_resultados(con):
    return con.execute("SELECT * FROM discos WHERE sin_resultados IS NOT NULL "
                       "ORDER BY sin_resultados DESC, artista COLLATE NOCASE").fetchall()


def n_resultados(con, disco_id):
    """Ediciones que se enseñarían del disco (no descartadas, de tiendas encendidas)."""
    return con.execute(
        "SELECT count(*) FROM ofertas WHERE disco_id=? AND descartada=0 "
        "AND tienda NOT IN (SELECT tienda FROM tiendas_apagadas)", (disco_id,)).fetchone()[0]


def descartar_oferta(con, oferta_id):
    con.execute("UPDATE ofertas SET descartada = 1 WHERE id = ?", (oferta_id,))
    con.commit()


def recuperar_descartadas(con, disco_id):
    con.execute("UPDATE ofertas SET descartada = 0 WHERE disco_id = ?", (disco_id,))
    con.commit()


def borrar_sin_resultados(con):
    """Borra del todo los discos de «Búsquedas sin resultado» (con sus portadas)."""
    for (i,) in con.execute("SELECT id FROM discos WHERE sin_resultados IS NOT NULL").fetchall():
        borrar_disco(con, i)


def borrar_disco(con, disco_id):
    con.execute("DELETE FROM discos WHERE id = ?", (disco_id,))
    con.commit()
    ruta_portada(disco_id).unlink(missing_ok=True)


def guardar_oferta(con, disco_id, o):
    """Inserta/actualiza una oferta y añade un punto al historial
    solo si el precio o el stock han cambiado desde el último."""
    t = ahora()
    con.execute(
        """INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, formato, sello, visto)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(disco_id, tienda, producto_id) DO UPDATE SET
             nombre=excluded.nombre, url=excluded.url, formato=excluded.formato,
             sello=excluded.sello, visto=excluded.visto""",
        (disco_id, o["tienda"], o["producto_id"], o["nombre"], o["url"],
         o.get("formato"), o.get("sello"), t),
    )
    oferta_id = con.execute(
        "SELECT id FROM ofertas WHERE disco_id=? AND tienda=? AND producto_id=?",
        (disco_id, o["tienda"], o["producto_id"]),
    ).fetchone()["id"]
    ultimo = con.execute(
        "SELECT precio, en_stock FROM precios WHERE oferta_id=? ORDER BY fecha DESC LIMIT 1",
        (oferta_id,),
    ).fetchone()
    nuevo = (o["precio"], int(o["en_stock"]))
    if ultimo is None or (ultimo["precio"], ultimo["en_stock"]) != nuevo:
        con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oferta_id, t, *nuevo))
    return oferta_id


def marcar_desaparecidas(con, disco_id, tienda, ids_vistos):
    """Una oferta que ya no aparece en la tienda se registra como sin stock."""
    filas = con.execute(
        "SELECT id, producto_id FROM ofertas WHERE disco_id=? AND tienda=?", (disco_id, tienda)
    ).fetchall()
    for f in filas:
        if f["producto_id"] in ids_vistos:
            continue
        ultimo = con.execute(
            "SELECT precio, en_stock FROM precios WHERE oferta_id=? ORDER BY fecha DESC LIMIT 1",
            (f["id"],),
        ).fetchone()
        if ultimo and ultimo["en_stock"]:
            con.execute("INSERT INTO precios VALUES (?,?,?,0)", (f["id"], ahora(), ultimo["precio"]))
