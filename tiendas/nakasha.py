"""Nakasha Discos (Madrid) — Shopify.

Su robots.txt permite el buscador. El listado completo (products.json)
responde enseguida «demasiadas peticiones» (429), así que se usa el
buscador de la tienda, una petición por disco:

    /search/suggest.json?q=CD <artista> <título>&resources[type]=product

Devuelve hasta 10 productos (también los agotados, con available=false), con
tipo (CD, LP...), precio, sello (vendor) e imagen. Se pide «CD» delante para
que los CDs salgan antes que los vinilos del mismo disco.

Nombres tipo 'CD The Cure ‎– Faith Nuevo precintado' o '... 2ª Mano': formato,
artista – título y estado. 2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://nakasha-spain.com"
_ESTADO = re.compile(r"\s+(nuevo precintado|nuevo|2ª mano|segunda mano)\s*$", re.I)
_FORMATO = re.compile(r"^(CD|LP|DVD|MC|Cassette|Single|EP)\b\s*", re.I)


def separar(titulo):
    """'CD The Cure ‎– Faith Nuevo precintado' -> ('The Cure', 'Faith', 'Nuevo precintado')."""
    t = " ".join(html.unescape(titulo).replace("‎", "").replace("‏", "").split())
    estado = _ESTADO.search(t)
    if estado:
        t = t[:estado.start()]
    t = _FORMATO.sub("", t)
    for sep in (" – ", " — ", " - "):
        if sep in t:
            artista, titulo = t.split(sep, 1)
            return artista.strip(), titulo.strip(), estado[1] if estado else None
    return "", t.strip(), estado[1] if estado else None


def _texto_busqueda(artista, titulo):
    return " ".join(re.sub(r"[^\w'.]+", " ", f"CD {artista} {titulo}").split())


class Nakasha:
    NOMBRE = "Nakasha Discos"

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

    def buscar(self, artista, titulo):
        d = self._get({"q": _texto_busqueda(artista, titulo), "resources[type]": "product",
                       "resources[limit]": 10})
        productos = ((d.get("resources") or {}).get("results") or {}).get("products") or []
        salida = []
        for p in productos:
            if (p.get("type") or "").upper() != "CD":
                continue
            art_p, tit_p, estado = separar(p.get("title") or "")
            if not coincide(artista, titulo, art_p, tit_p):
                continue
            try:
                precio = round(float(p.get("price")) * 100)
            except (TypeError, ValueError):
                continue
            imagen = p.get("image") or (p.get("featured_image") or {}).get("url")
            if imagen and imagen.startswith("//"):
                imagen = "https:" + imagen
            usado = estado and "mano" in estado.lower()
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": str(p["id"]),
                "nombre": f"{art_p} – {tit_p}",
                "url": WEB + (p.get("url") or f"/products/{p.get('handle')}").split("?")[0],
                "precio": precio,
                "en_stock": bool(p.get("available")),
                "formato": "CD (2ª mano)" if usado else "CD",
                "sello": (p.get("vendor") or "").strip() or None,
                "imagen": imagen,
            })
        return salida


tienda = Nakasha()
