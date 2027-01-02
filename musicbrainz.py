"""Cliente de MusicBrainz compartido por las portadas y la búsqueda por artista.

MusicBrainz pide como máximo una petición por segundo y un User-Agent
identificable. Toda la app pasa por `pedir`, así el límite se respeta aunque
varias cosas consulten a la vez (actualización de portadas y búsqueda web).
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from tiendas import USER_AGENT, normalizar

URL_BASE = "https://musicbrainz.org/ws/2/"
URL_PORTADA = "https://coverartarchive.org/release-group/{}/front-250"
PAUSA = 1.1          # segundos entre peticiones (los tests la ponen a 0)
REINTENTOS = 3       # tras un 429/503
DURACION_CACHE = 600
POR_PAGINA = 100
MAX_PAGINAS = 5      # 500 grupos como mucho: más haría tardar la búsqueda (1 s por página)

_lock = threading.Lock()
_ultima = 0.0
_cache = {}          # (ruta, params ordenados) -> (cuándo, respuesta)


class ErrorMusicBrainz(Exception):
    """Fallo de red o de HTTP tras agotar los reintentos (`codigo`: el HTTP, si lo hubo)."""

    def __init__(self, mensaje, codigo=None):
        super().__init__(mensaje)
        self.codigo = codigo


class ListaDiscos(list):
    """Lista de discos; `truncada` indica que MusicBrainz tenía más de los que se leyeron."""
    truncada = False


def _descargar(url):
    """Única función que toca la red; los tests la sustituyen."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def _en_cache(clave):
    guardado = _cache.get(clave)
    if guardado and time.monotonic() - guardado[0] < DURACION_CACHE:
        return guardado[1]
    return None


def pedir(ruta, params):
    """GET a MusicBrainz con `fmt=json`. Devuelve el JSON ya descodificado."""
    clave = (ruta, tuple(sorted((str(k), str(v)) for k, v in params.items())))
    url = URL_BASE + ruta + "/?" + urllib.parse.urlencode({**params, "fmt": "json"})
    guardado = _en_cache(clave)
    if guardado is not None:     # sin tocar el lock: puede estar retenido por una descarga lenta
        return guardado
    # El lock cubre también la pausa y los reintentos: mientras uno espera, nadie más consulta
    with _lock:
        guardado = _en_cache(clave)
        if guardado is not None:
            return guardado
        global _ultima
        try:
            for i in range(REINTENTOS + 1):
                espera = PAUSA - (time.monotonic() - _ultima)
                if espera > 0:
                    time.sleep(espera)
                try:
                    cuerpo = _descargar(url)
                except urllib.error.HTTPError as e:
                    _ultima = time.monotonic()
                    if e.code in (429, 503) and i < REINTENTOS:
                        # MusicBrainz responde 503 a menudo cuando va cargado: esperar cada vez más
                        time.sleep(3 * (i + 1))
                        continue
                    raise ErrorMusicBrainz(f"MusicBrainz respondió {e.code}", e.code) from e
                _ultima = time.monotonic()
                break
            respuesta = json.loads(cuerpo)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErrorMusicBrainz(f"No se pudo consultar MusicBrainz: {e}") from e
        ahora = time.monotonic()
        for k in [k for k, (cuando, _) in _cache.items() if ahora - cuando >= DURACION_CACHE]:
            del _cache[k]        # que no crezca sin límite en un servidor que lleva meses encendido
        _cache[clave] = (ahora, respuesta)
        return respuesta


def frase(texto):
    """Texto entre comillas para una consulta Lucene, escapando la barra y las comillas."""
    return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _anios(vida):
    inicio = (vida or {}).get("begin") or ""
    fin = (vida or {}).get("end") or ""
    if not inicio[:4].isdigit():
        return ""
    return f"{inicio[:4]}–{fin[:4]}" if fin[:4].isdigit() else f"desde {inicio[:4]}"


def _datos_artista(a):
    return {"mbid": a["id"], "nombre": a.get("name", ""), "aclaracion": a.get("disambiguation") or "",
            "pais": a.get("country") or "", "anios": _anios(a.get("life-span"))}


def buscar_artistas(nombre):
    datos = pedir("artist", {"query": f"artist:{frase(nombre)}", "limit": 10})
    return [{**_datos_artista(a), "puntuacion": int(a.get("score", 0))} for a in datos.get("artists", [])]


def candidato_claro(candidatos):
    """El candidato si es el único con puntuación alta y ningún otro se llama igual
    (homónimos, como los dos «Nirvana»); con dudas, None (que elija el usuario)."""
    claros = [c for c in candidatos if c["puntuacion"] >= 90]
    if len(claros) != 1:
        return None
    nombre = normalizar(claros[0]["nombre"])
    if any(c is not claros[0] and normalizar(c["nombre"]) == nombre for c in candidatos):
        return None
    return claros[0]


_RYM = re.compile(r"https?://(?:www\.)?rateyourmusic\.com/artist/([^\s/?#'\"<>]+)/?", re.I)


def artista_del_album(mbid):
    """Id del artista de un álbum ('release group'); el primero, si son varios. O None."""
    creditos = pedir(f"release-group/{mbid}", {"inc": "artist-credits"}).get("artist-credit") or []
    return next((c["artist"]["id"] for c in creditos if (c.get("artist") or {}).get("id")), None)


def enlace_rym(mbid):
    """Página del artista en Rate Your Music según MusicBrainz, o None si no la tiene apuntada.
    No se puede deducir del nombre: RYM usa unas veces guiones («the-cure») y otras guiones
    bajos («ac_dc»), y numera los artistas que se llaman igual."""
    for r in pedir(f"artist/{mbid}", {"inc": "url-rels"}).get("relations") or []:
        encontrado = _RYM.fullmatch((r.get("url") or {}).get("resource") or "")
        if encontrado and not r.get("ended"):
            return f"https://rateyourmusic.com/artist/{encontrado[1]}"
    return None


def artista(mbid):
    return _datos_artista(pedir(f"artist/{mbid}", {}))


def _clase(rg):
    secundarios = rg.get("secondary-types") or []
    if "Live" in secundarios:
        return "directo"
    if "Compilation" in secundarios:
        return "recopilatorio"
    if secundarios:      # Soundtrack, Remix, Demo…: no son discos que se sigan
        return None
    return {"Album": "album", "EP": "ep"}.get(rg.get("primary-type"))


def discografia(mbid):
    discos = ListaDiscos()
    offset = 0
    for _ in range(MAX_PAGINAS):
        datos = pedir("release-group", {"artist": mbid, "type": "album|ep", "limit": POR_PAGINA,
                                        "offset": offset})
        grupos = datos.get("release-groups", [])
        for rg in grupos:
            clase = _clase(rg)
            if clase:
                fecha = rg.get("first-release-date") or ""
                discos.append({"mbid": rg["id"], "titulo": rg.get("title", ""), "clase": clase,
                               "anio": int(fecha[:4]) if fecha[:4].isdigit() else None})
        offset += POR_PAGINA
        if not grupos or offset >= datos.get("release-group-count", 0):
            break
    else:
        discos.truncada = True
    discos.sort(key=lambda d: (d["anio"] is None, d["anio"] or 0, d["titulo"].lower()))
    return discos
