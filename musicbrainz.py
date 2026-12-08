"""Cliente de MusicBrainz compartido por las portadas y la búsqueda por artista.

MusicBrainz pide como máximo una petición por segundo y un User-Agent
identificable. Toda la app pasa por `pedir`, así el límite se respeta aunque
varias cosas consulten a la vez (actualización de portadas y búsqueda web).
"""
import json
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

_lock = threading.Lock()
_ultima = 0.0
_cache = {}          # (ruta, params ordenados) -> (cuándo, respuesta)


class ErrorMusicBrainz(Exception):
    """Fallo de red o de HTTP tras agotar los reintentos."""


def _descargar(url):
    """Única función que toca la red; los tests la sustituyen."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def pedir(ruta, params):
    """GET a MusicBrainz con `fmt=json`. Devuelve el JSON ya descodificado."""
    clave = (ruta, tuple(sorted((str(k), str(v)) for k, v in params.items())))
    url = URL_BASE + ruta + "/?" + urllib.parse.urlencode({**params, "fmt": "json"})
    # El lock cubre también la pausa y los reintentos: mientras uno espera, nadie más consulta
    with _lock:
        guardado = _cache.get(clave)
        if guardado and time.monotonic() - guardado[0] < DURACION_CACHE:
            return guardado[1]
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
                    raise ErrorMusicBrainz(f"MusicBrainz respondió {e.code}") from e
                _ultima = time.monotonic()
                break
            respuesta = json.loads(cuerpo)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErrorMusicBrainz(f"No se pudo consultar MusicBrainz: {e}") from e
        _cache[clave] = (time.monotonic(), respuesta)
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
    discos = []
    offset = 0
    while True:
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
    discos.sort(key=lambda d: (d["anio"] is None, d["anio"] or 0, d["titulo"].lower()))
    return discos
