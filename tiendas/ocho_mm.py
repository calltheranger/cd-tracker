"""8mm Records (Barcelona) — su web propia (plataforma eshop-next de Common Ground).

No se puede buscar disco a disco en su web: el buscador lo tienen desactivado
(la página /search responde 404) y las direcciones filtradas del catálogo
(/catalogue?term=..., /catalogue?artists=...) también. En cambio el mapa del
sitio publica todas sus fichas:

 1. Se descarga el mapa del sitio (un XML con unas 37.000 direcciones, ~6 MB)
    una vez por actualización; cada dirección es /release/<id>/<artista-y-título>.
 2. Para cada disco se eligen en local las direcciones de ese artista con las
    palabras de ese título, y solo se abren esas fichas (normalmente 0-2): la
    ficha trae el artista y el título renderizados, el formato («1x CD»,
    «2x CD»...), el precio con IVA, el stock y el sello. Solo valen los CD.

Si un lanzamiento tiene varias copias en venta, la ficha lista una oferta por
copia: se toma la más barata. robots.txt lo permite todo. 2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.error
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide, normalizar

WEB = "https://www.8mm-records.com"
MAPA = f"{WEB}/sitemap.xml"
CACHE_SEGUNDOS = 20 * 60   # el mapa es enorme y no cambia de una actualización a otra
_FICHA = re.compile(r"<loc>(https://www\.8mm-records\.com/release/(\d+)/([^<]+))</loc>")
_PRODUCTO = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
_ARTISTA = re.compile(r'<h1><span><a href="[^"]*">([^<]*)</a>')
_TITULO = re.compile(r"<h2>([^<]*)</h2>")
# El formato del ejemplar: «1<!-- -->x<!-- --> <!-- -->CD</span>...» (un 1x CD, un 2x LP...)
_FORMATO = re.compile(r"<span>(\d+)<!-- -->x<!-- --> <!-- -->([^<]+)</span>")
_IMAGEN = re.compile(r'<img alt="[^"]*?- main"[^>]*src="([^"]*)"')


def _enlace(slug):
    return f" {normalizar(slug.replace('-', ' '))} "


def _del_artista(artista, slug):
    """¿La dirección de la ficha es de este artista? El enlace junta artista y
    título con guiones ('madonna-like-a-virgin'), así que basta con que el
    nombre del artista esté entero en el enlace (sin el «The» delante)."""
    enlace = _enlace(slug)
    a = normalizar(artista)
    variantes = {a}
    if a.startswith("the "):
        variantes.add(a[4:])
    return any(v and f" {v} " in enlace for v in variantes)


def _con_palabras(palabras, slug):
    enlace = _enlace(slug)
    return all(f" {p} " in enlace for p in palabras)


def _producto(s):
    for m in _PRODUCTO.finditer(s):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if d.get("@type") == "Product":
            return d
    return None


class OchoMM:
    NOMBRE = "8mm Records"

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
        """[(url, id, artista-título del enlace)] de todas las fichas del mapa del sitio."""
        with self._lock:
            if self._fichas is None or time.monotonic() - self._fichas_t > CACHE_SEGUNDOS:
                self._fichas = _FICHA.findall(self._get(MAPA))
                self._fichas_t = time.monotonic()
            return self._fichas

    def _ficha(self, url):
        """Datos de la ficha (o None si no es un CD o ya no está en venta)."""
        try:
            s = self._get(url)
        except urllib.error.HTTPError as e:
            if e.code == 404:   # ficha retirada de la web: como si no estuviera
                return None
            raise
        d = _producto(s)
        if not d:
            return None
        ofertas = d.get("offers") or []
        if isinstance(ofertas, dict):   # una copia; con varias llega una lista
            ofertas = [ofertas]
        precios = [o["price"] for o in ofertas if o.get("price") is not None]
        if not precios:
            return None
        fmt = _FORMATO.search(s)
        if not fmt or fmt.group(2) != "CD":   # «1x CD», «2x CD»... (los vinilos, fuera)
            return None
        h1 = _ARTISTA.search(s)
        if not h1:
            return None
        h2 = _TITULO.search(s, h1.end())
        imagen = _IMAGEN.search(s)
        qty = int(fmt.group(1))
        return {
            "artista": html.unescape(h1.group(1)).strip(),
            "titulo": html.unescape(h2.group(1)).strip() if h2 else "",
            "precio": round(min(precios) * 100),
            "en_stock": any((o.get("availability") or "").endswith("/InStock") for o in ofertas),
            "formato": "CD" if qty == 1 else f"{qty}xCD",
            "sello": (d.get("brand") or {}).get("name") or None,
            "imagen": imagen.group(1) if imagen else None,
        }

    def buscar(self, artista, titulo):
        palabras = normalizar(titulo).split()
        candidatas = [
            (url, pid) for url, pid, slug in self._mapa()
            if _del_artista(artista, slug) and _con_palabras(palabras, slug)
        ]
        salida = []
        for url, pid in candidatas[:15]:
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


tienda = OchoMM()
