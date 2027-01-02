"""Portadas y año de los discos.

1. MusicBrainz (base de datos abierta de música) para identificar el disco y
   Cover Art Archive para descargar su portada. Uso libre; MusicBrainz pide
   como máximo una petición por segundo.
2. Si no hay, la imagen del producto en alguna tienda (EGE Botiga la da).

La portada se descarga una vez y se guarda en portadas/<id_disco>.jpg.
El año (de la primera edición del álbum) sale también de MusicBrainz.
"""
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import db
import musicbrainz
from tiendas import USER_AGENT, coincide

REINTENTAR_TRAS = timedelta(days=7)  # si no se encontró, volver a probar pasada una semana
TAMANO_MAXIMO = 3 * 1024 * 1024

_cache_mb = {}   # (artista, título) -> (cuándo, (id, año)): portada y año usan la misma consulta


def _abrir(url, intentos=5):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for i in range(intentos):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.headers.get_content_type(), r.read(TAMANO_MAXIMO + 1)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, None
            if e.code in (429, 503) and i < intentos - 1:
                # MusicBrainz responde 503 a menudo cuando va cargado: esperar cada vez más
                time.sleep(3 * (i + 1))
                continue
            raise
    return None, None


def _musicbrainz(artista, titulo):
    """Devuelve (id del 'release group', año de su primera edición) o (None, None).
    El 'release group' es el álbum, sin importar la edición."""
    clave = (artista, titulo)
    guardado = _cache_mb.get(clave)
    if not guardado or time.monotonic() - guardado[0] > 3600:   # solo dura una actualización
        guardado = _cache_mb[clave] = (time.monotonic(), _consultar_musicbrainz(artista, titulo))
    return guardado[1]


def id_album(artista, titulo):
    """Id del álbum ('release group') en MusicBrainz, o None."""
    return _musicbrainz(artista, titulo)[0]


def _consultar_musicbrainz(artista, titulo):
    q = f"artist:{musicbrainz.frase(artista)} AND releasegroup:{musicbrainz.frase(titulo)}"
    datos = musicbrainz.pedir("release-group", {"query": q, "limit": 10})
    for rg in datos.get("release-groups", []):
        nombre_artista = "".join(c.get("name", "") + c.get("joinphrase", "") for c in rg.get("artist-credit", []))
        if coincide(artista, titulo, nombre_artista, rg.get("title", "")):
            fecha = rg.get("first-release-date") or ""
            return rg["id"], (int(fecha[:4]) if fecha[:4].isdigit() else None)
    return None, None


def _es_imagen(tipo, datos):
    return bool(datos) and (tipo or "").startswith("image/") and len(datos) <= TAMANO_MAXIMO


def buscar(artista, titulo, imagenes_tienda=(), mbid=None):
    """Devuelve (bytes_imagen, fuente) o (None, None). Con mbid (ya conocido) no
    se busca en MusicBrainz.
    Si MusicBrainz falla y la tienda no tiene imagen, relanza el error para
    que no cuente como intento y se pruebe otra vez en la próxima actualización."""
    fallo = None
    try:
        mbid = mbid or _musicbrainz(artista, titulo)[0]
        if mbid:
            tipo, datos = _abrir(musicbrainz.URL_PORTADA.format(mbid))
            if _es_imagen(tipo, datos):
                return datos, "Cover Art Archive"
    except Exception as e:
        fallo = e
    for url, tienda in imagenes_tienda:
        try:
            tipo, datos = _abrir(url)
        except Exception as e:
            fallo = fallo or e
            continue
        if _es_imagen(tipo, datos):
            return datos, tienda
    if fallo:
        raise fallo
    return None, None


def toca_buscar(disco):
    if db.ruta_portada(disco["id"]).exists():
        return False
    if not disco["portada_intento"]:
        return True
    return datetime.now() - datetime.fromisoformat(disco["portada_intento"]) > REINTENTAR_TRAS


def actualizar_portada(con, disco, imagenes_tienda=(), forzar=False, previa=False):
    """Busca y guarda la portada si aún no la tiene. Devuelve un texto de error o None.
    previa=True: primer intento, antes de que las tiendas respondan; si no se encuentra
    no se apunta como intento, para que luego se pruebe también con las imágenes de las tiendas."""
    if not db.existe_disco(con, disco["id"]) or (not forzar and not toca_buscar(disco)):
        return None
    try:
        datos, fuente = buscar(disco["artista"], disco["titulo"], imagenes_tienda, disco["mbid"])
    except Exception as e:  # sin portada no pasa nada; se reintenta más adelante
        return f"Portada de {disco['artista']} – {disco['titulo']}: {e}"
    if previa and not datos:
        return None
    if datos and db.existe_disco(con, disco["id"]):
        ruta = db.ruta_portada(disco["id"])
        ruta.parent.mkdir(exist_ok=True)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_bytes(datos)
        tmp.replace(ruta)
    con.execute("UPDATE discos SET portada_intento=?, portada_fuente=? WHERE id=?",
                (db.ahora(), fuente, disco["id"]))
    con.commit()
    return None


def actualizar_anio(con, disco):
    """Busca el año si aún no lo tiene (si no se encontró, se reintenta pasada
    una semana). Devuelve un texto de error o None."""
    if disco["anio"] or not db.existe_disco(con, disco["id"]):
        return None
    if disco["anio_intento"] and datetime.now() - datetime.fromisoformat(disco["anio_intento"]) < REINTENTAR_TRAS:
        return None
    try:
        _, anio = _musicbrainz(disco["artista"], disco["titulo"])
    except Exception as e:  # se reintenta en la próxima actualización
        return f"Año de {disco['artista']} – {disco['titulo']}: {e}"
    con.execute("UPDATE discos SET anio=?, anio_intento=? WHERE id=?", (anio, db.ahora(), disco["id"]))
    con.commit()
    return None
