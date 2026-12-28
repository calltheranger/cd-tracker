"""Música Autónoma (Donostia) — Shopify (hcpunk.com).

hcpunk.com es una plataforma donde venden varias tiendas de punk y hardcore
(Música Autónoma, Discos 100, Four Skulls, Munsterama...): el campo «vendor»
de cada ficha es la tienda que vende, no el sello. Se siguen todas las
ofertas de la web: están a la venta ahí mismo, cada una con su precio.

El listado completo (products.json) y las páginas de colección responden en
seguida «demasiadas peticiones» (429), así que se usa el buscador, una
petición por disco (como en Nakasha y Supersonic):

    /search/suggest.json?q=<artista> <título>&resources[type]=product

Devuelve hasta 10 productos (también los agotados, con available=false), con
tipo, precio e imagen. El campo «type» a veces viene vacío; entonces el
formato se deduce del título, que lo trae como un campo más tras el
artista – título:

  'Gorilla Biscuits – Gorilla Biscuits - CD - 2024 - Revelation Records –
   Revelation: 4 - NUEVO / PRECINTADO - NEW / SEALED.'
  'Biscuit - Biscuit - CD'

Solo valen los CD. Los de segunda mano traen el estado después del formato
('... - CD - CD Muy Buen Estado (VG+) / Portada Muy Buen Estado (VG+)') y se
marcan como «CD (2ª mano)». Si llenan los 10 resultados sin que salga el
disco, se prueba también solo con el título. 2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://hcpunk.com"
# Campos del título separados por « - » tras el artista – título: el formato
# («CD», «2xCD», «7"», «LP»...), el año, el sello, el estado...
_FORMATO = re.compile(r"^(?:(\d+)\s*x\s*)?(CD|LP|EP|7\"|12\"|MC|Casete|Cassette|DVD|Vinilo)(\+\S+)?$", re.I)
# El «type» que declara Shopify («CD», «Vinilo»...). Sin tipo ni formato en el
# título, el enlace suele decirlo: gorilla-biscuits-...-cd-2024-revelation-...
_TYPE_CD = re.compile(r"^(?:(\d+)\s*x\s*)?CD(?:\+\S+)?$", re.I)
_CD_EN_ENLACE = re.compile(r"(?:^|-)(?:(\d+)x?)?cd(?:-|$)", re.I)
# Segunda mano: '... - CD - CD Muy Buen Estado (VG+) / Portada Muy Buen Estado (VG+)'
_SEGUNDA_MANO = re.compile(r"buen estado|como nuevo|2ª mano|segunda mano|\bvg\+?\b|\bnm\b", re.I)


def _texto_busqueda(texto):
    return " ".join(re.sub(r"[^\w'.]+", " ", texto).split())


def _formato_cd(campo):
    """'CD' -> 'CD'; '2xCD' -> '2xCD'; 'LP', '7"'... -> None (no es un CD)."""
    m = _FORMATO.match(campo)
    if not m or m.group(2).upper() != "CD":
        return None
    n = int(m.group(1) or 1)
    return ("CD" if n == 1 else f"{n}xCD") + (m.group(3) or "")


def separar(titulo):
    """'Gorilla Biscuits – Gorilla Biscuits - CD - 2024 - Revelation Records –
    Revelation: 4 - NUEVO / PRECINTADO - NEW / SEALED.' ->
    ('Gorilla Biscuits', 'Gorilla Biscuits', 'CD', False).

    El artista va antes del primer « – » (o « - »); el título son los campos
    previos al formato; el resto (año, sello, estado...) se usa solo para saber
    si es de segunda mano. Sin separador: artista vacío y título entero."""
    t = " ".join(html.unescape(titulo).replace("‎", "").replace("‏", "").split())
    for sep in (" – ", " — ", " - "):
        if sep in t:
            artista, resto = t.split(sep, 1)
            break
    else:
        return "", t, None, False
    campos = resto.split(" - ")
    cortado, formato = len(campos), None
    for i, c in enumerate(campos):
        if _FORMATO.match(c.strip()):
            cortado, formato = i, c.strip()
            break
    titulo = " - ".join(campos[:cortado]).strip()
    usado = bool(formato and _SEGUNDA_MANO.search(" - ".join(campos[cortado + 1:])))
    return artista.strip(), titulo.strip(), formato, usado


class MusicaAutonoma:
    NOMBRE = "Música Autónoma"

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
            o = self._oferta(p, artista, titulo)
            if o:
                salida.append(o)
        return salida

    def _oferta(self, p, artista, titulo):
        tipo = (p.get("type") or "").strip()
        art_p, tit_p, formato, usado = separar(p.get("title") or "")
        if tipo and not _TYPE_CD.match(tipo):
            return None   # Shopify declara el tipo: «Vinilo», «Casete»...
        if formato:
            formato = _formato_cd(formato)
            if not formato:   # el título dice LP, 7", Vinilo...
                return None
        elif tipo:
            formato = tipo
        elif _CD_EN_ENLACE.search(p.get("handle") or ""):
            formato = "CD"
        else:
            return None   # no se puede saber si es un CD
        if not coincide(artista, titulo, art_p, tit_p):
            return None
        try:
            precio = round(float(p.get("price")) * 100)
        except (TypeError, ValueError):
            return None
        imagen = p.get("image") or (p.get("featured_image") or {}).get("url")
        if imagen and imagen.startswith("//"):
            imagen = "https:" + imagen
        return {
            "tienda": self.NOMBRE,
            "producto_id": str(p["id"]),
            "nombre": f"{art_p} – {tit_p}",
            "url": WEB + (p.get("url") or f"/products/{p.get('handle')}").split("?")[0],
            "precio": precio,
            "en_stock": bool(p.get("available")),
            "formato": f"{formato} (2ª mano)" if usado else formato,
            "sello": None,   # el vendor es la tienda que vende, no el sello
            "imagen": imagen,
        }


tienda = MusicaAutonoma()
