"""Supersonic Discos (Santander) — Shopify.

Su robots.txt permite el buscador. Como en Nakasha, una petición por disco:

    /search/suggest.json?q=<artista> <título>&resources[type]=product

(sin «CD» delante: aquí empeora los resultados). Si llena los 10 resultados
sin que salga el CD, se prueba también solo con el título.

Devuelve hasta 10 productos (también los agotados, con available=false), con
tipo (CD, LP, LP en color...), precio e imagen. Nombres tipo
'Fontaines D.C. - Dopamine Chamber'. El vendor es la propia tienda, así que no
hay sello. 2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://discossupersonicsantander.com"
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x?\s*)?cd([^a-z]|$)", re.I)   # CD, 2CD, CD+DVD... pero no SACD


def separar(titulo):
    t = " ".join(html.unescape(titulo).split())
    for sep in (" – ", " — ", " - "):
        if sep in t:
            artista, titulo = t.split(sep, 1)
            return artista.strip(), titulo.strip()
    return "", t


def _texto_busqueda(texto):
    return " ".join(re.sub(r"[^\w'.]+", " ", texto).split())


class Supersonic:
    NOMBRE = "Supersonic Discos"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()

    def _get(self, params):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        url = f"{WEB}/search/suggest.json?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def _buscar(self, texto):
        d = self._get({"q": _texto_busqueda(texto), "resources[type]": "product", "resources[limit]": 10})
        return ((d.get("resources") or {}).get("results") or {}).get("products") or []

    def buscar(self, artista, titulo):
        productos = self._buscar(f"{artista} {titulo}")
        salida = self._filtrar(productos, artista, titulo)
        if not salida and len(productos) >= 10:
            salida = self._filtrar(self._buscar(titulo), artista, titulo)
        return salida

    def _filtrar(self, productos, artista, titulo):
        salida = []
        for p in productos:
            tipo = (p.get("type") or "").strip()
            if not _ES_CD.search(tipo):
                continue
            art_p, tit_p = separar(p.get("title") or "")
            if not coincide(artista, titulo, art_p, tit_p):
                continue
            try:
                precio = round(float(p.get("price")) * 100)
            except (TypeError, ValueError):
                continue
            imagen = p.get("image") or (p.get("featured_image") or {}).get("url")
            if imagen and imagen.startswith("//"):
                imagen = "https:" + imagen
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": str(p["id"]),
                "nombre": f"{art_p} – {tit_p}",
                "url": WEB + (p.get("url") or f"/products/{p.get('handle')}").split("?")[0],
                "precio": precio,
                "en_stock": bool(p.get("available")),
                "formato": tipo,
                "sello": None,
                "imagen": imagen,
            })
        return salida


tienda = Supersonic()
