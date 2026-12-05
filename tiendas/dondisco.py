"""Don Disco (Lugo) — PrestaShop 1.6.

No tiene robots.txt (no pone restricciones). Búsqueda:
    /buscar?controller=search&search_query=<texto>&n=100
Cada producto trae nombre, precio con IVA, disponibilidad (schema.org) e
imagen. No hay ficha técnica: el artista y el formato van solo en el nombre,
escrito de varias formas: 'Cure CD Wish', 'Cure | Cd Bloodflowers',
'Christian Escuredo / Cd Inesperadamente'. Se parte por la palabra del formato
(CD, 2CD, CD+DVD...): antes, el artista; después, el título. Lo que no lleva
CD en el nombre (vinilos, DVD...) se descarta.

Se busca por el título (como en las tiendas WooCommerce) y, si hay más
resultados de los que caben, además por artista + título. 2 s entre peticiones.
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://dondisco.net"
POR_PAGINA = 100
_FORMATO = re.compile(r"(?<![a-z])((?:\d+\s*x?\s*)?cds?(?:\s*\+\s*(?:dvd|blu-?ray|libro|lp))?)(?![a-z])", re.I)


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def separar(nombre):
    """'Cure | Cd Bloodflowers' -> ('Cure', 'Bloodflowers', 'CD'); None si no es un CD."""
    m = _FORMATO.search(nombre)
    if not m:
        return None
    artista = nombre[:m.start()].strip(" |/-–·,")
    titulo = nombre[m.end():].strip(" |/-–·,")
    formato = re.sub(r"\s+", "", m[1]).upper()
    return artista, titulo, formato


def _precio(texto):
    m = re.search(r"([\d.]+),(\d{2})", texto or "")
    return int(m[1].replace(".", "")) * 100 + int(m[2]) if m else None


class DonDisco:
    NOMBRE = "Don Disco"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()

    def _html(self, ruta):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        req = urllib.request.Request(WEB + ruta, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    def _buscar(self, texto):
        """(productos, total de resultados)."""
        h = self._html("/buscar?" + urllib.parse.urlencode({
            "controller": "search", "orderby": "position", "orderway": "desc",
            "search_query": texto, "n": POR_PAGINA}))
        total = re.search(r"(\d+)\s+resultados? encontrados?", h)
        productos = []
        for bloque in h.split('class="ajax_block_product')[1:]:
            nombre = re.search(r'class="product-name"[^>]*title="([^"]*)"', bloque)
            enlace = re.search(r'class="product-name" href="([^"?]+)', bloque)
            pid = re.search(r'data-id-product="(\d+)"', bloque) or re.search(r"/(\d+)-[^/]*\.html", enlace[1] if enlace else "")
            precio = re.search(r'class="price product-price"[^>]*>([^<]*)<', bloque)
            if not (nombre and enlace and pid and precio):
                continue
            disponible = re.search(r'itemprop="availability" href="https?://schema\.org/(\w+)"', bloque)
            imagen = re.search(r'<img[^>]*src="([^"]+)"', bloque)
            productos.append({
                "id": pid[1],
                "nombre": " ".join(html.unescape(nombre[1]).split()),
                "url": enlace[1],
                "precio": _precio(precio[1]),
                "en_stock": disponible[1] in ("InStock", "LimitedAvailability") if disponible else True,
                "imagen": imagen[1] if imagen else None,
            })
        return productos, int(total[1]) if total else len(productos)

    def buscar(self, artista, titulo):
        productos, total = self._buscar(titulo)
        if total > len(productos):  # título muy corriente: que no se pierda entre otros
            productos += self._buscar(f"{artista} {titulo}")[0]
        salida, vistos = [], set()
        for p in productos:
            partes = separar(p["nombre"])
            if p["id"] in vistos or not p["precio"] or not partes:
                continue
            art_p, tit_p, formato = partes
            if not coincide(artista, titulo, art_p, tit_p):
                continue
            vistos.add(p["id"])
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": p["id"],
                "nombre": f"{art_p} – {tit_p}",
                "url": p["url"],
                "precio": p["precio"],
                "en_stock": p["en_stock"],
                "formato": formato,
                "sello": None,
                "imagen": p["imagen"],
            })
        return salida


tienda = DonDisco()
