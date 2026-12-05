"""Jazz Messengers (Barcelona) — PrestaShop.

Su robots.txt prohíbe el buscador (search, search_query...) y pasar de
página en los listados (?page=, ?p=), así que no se usan. Sí permite el mapa
del sitio y las fichas de producto:

 1. Se descarga el mapa del sitio en español (unas 30.000 fichas, ~12 MB en
    2 archivos) una vez por actualización. Cada dirección lleva el artista y
    el título: /es/<id>/<artista>/<título>; el título a veces va todo junto
    ('thepavilionofdreams-limitededition-').
 2. Para cada disco se buscan en local las fichas de ese artista con ese
    título, y solo se abren esas (normalmente 0-2): la ficha trae el formato
    (característica FORMATO: CD, LP...), el precio con IVA, el stock y el sello.
2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide, mismo_artista, normalizar

WEB = "https://www.jazzmessengers.com"
MAPAS = [f"{WEB}/1_es_0_sitemap.xml", f"{WEB}/1_es_1_sitemap.xml"]
CACHE_SEGUNDOS = 20 * 60
_FICHA = re.compile(r"<loc><!\[CDATA\[(https://www\.jazzmessengers\.com/es/(\d+)/([^/\]]+)/([^/\]]+))\]\]></loc>")
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x\s*)?cd([^a-z]|$)", re.I)   # CD, 2CD, 2xCD... pero no CDr ni SACD


def _junto(texto):
    return normalizar(texto).replace(" ", "")


class JazzMessengers:
    NOMBRE = "Jazz Messengers"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()
        self._lock = threading.Lock()
        self._fichas, self._fichas_t = None, 0.0

    def _get(self, url):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", "replace")

    def _mapa(self):
        """[(url, id, artista del enlace, título del enlace sin separadores)] de todas las fichas."""
        with self._lock:
            if self._fichas is None or time.monotonic() - self._fichas_t > CACHE_SEGUNDOS:
                fichas = {}
                for mapa in MAPAS:
                    for url, pid, art, tit in _FICHA.findall(self._get(mapa)):
                        fichas[pid] = (url, pid, art.replace("-", " "), _junto(tit))
                self._fichas, self._fichas_t = list(fichas.values()), time.monotonic()
            return self._fichas

    def _ficha(self, url):
        """Datos de la ficha (o None si no es un CD)."""
        s = self._get(url)
        m = re.search(r'data-product="([^"]*)"', s)
        if not m:
            return None
        p = json.loads(html.unescape(m[1]))
        caract = {f.get("name", "").upper(): f.get("value", "") for f in p.get("features") or []}
        formato = caract.get("FORMATO", "")
        if not _ES_CD.search(formato):
            return None
        artista = None
        for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', s, re.S):
            try:
                d = json.loads(b)
            except ValueError:
                continue
            if d.get("@type") == "Product":
                artista = html.unescape((d.get("brand") or {}).get("name") or "")
        imagen = (p.get("cover") or {}).get("bySize", {}).get("home_default", {}).get("url") \
            if isinstance(p.get("cover"), dict) else None
        n_discos = caract.get("NUMERO DE DISCOS", "1")
        return {
            "artista": artista,
            "titulo": html.unescape(p.get("name") or ""),
            "precio": round(float(p.get("price_amount") or 0) * 100),
            "en_stock": p.get("availability") == "available" and int(p.get("quantity") or 0) > 0,
            "formato": formato if n_discos in ("", "1") else f"{n_discos}x{formato}",
            "sello": caract.get("CÓDIGO DE SELLO") or None,
            "imagen": imagen,
        }

    def buscar(self, artista, titulo):
        palabras = normalizar(titulo).split()
        candidatas = [
            (url, pid) for url, pid, art, tit in self._mapa()
            # El título del enlace puede ir todo junto: basta con que contenga cada palabra
            if mismo_artista(artista, art) and all(p in tit for p in palabras)
        ]
        salida = []
        for url, pid in candidatas[:10]:
            f = self._ficha(url)
            if not f or f["precio"] <= 0:
                continue
            if not coincide(artista, titulo, f["artista"] or artista, f["titulo"]):
                continue
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": pid,
                "nombre": f"{f['artista'] or artista} – {f['titulo']}",
                "url": url,
                "precio": f["precio"],
                "en_stock": f["en_stock"],
                "formato": f["formato"],
                "sello": f["sello"],
                "imagen": f["imagen"],
            })
        return salida


tienda = JazzMessengers()
