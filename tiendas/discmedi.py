"""Discmedi Blau (Barcelona) — PrestaShop.

Su robots.txt prohíbe el buscador (/es/busqueda, search_query...), pero permite
el catálogo (/es/catalogo) y sus filtros (?q=...). Se usa el filtro de artista:

 1. Una vez por actualización se pide el catálogo y se lee la lista de
    artistas del filtro «Artista/Grupo» (unos 5.000), cada uno con su enlace
    ya filtrado: /es/catalogo?q=Artista%5C/Grupo-R.E.M.
 2. Para cada disco se abren solo los filtros de los artistas que coinciden
    (normalmente uno). Cada producto trae artista, título, formato (CD, 2CD,
    LP...), precio con IVA y si se puede añadir al carrito.

Se piden en JSON (como hace la propia web al filtrar) y comprimidos: la
respuesta trae todos los filtros y ocupa ~7 MB, pero comprimida ~250 KB.

Stock: si el producto no tiene botón de carrito es que no hay unidades
(la ficha dice «bajo petición, entrega en 15 días»); se marca como agotado.
2 s entre peticiones.
"""
import gzip
import html
import json
import re
import threading
import time
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide, mismo_artista

WEB = "https://www.discmedi.com"
CATALOGO = WEB + "/es/catalogo"
CACHE_SEGUNDOS = 20 * 60
MAX_PAGINAS = 10            # 20 productos por página
_ARTISTA = re.compile(r'<a href="(https://www\.discmedi\.com/es/catalogo\?q=Artista%5C/Grupo-[^"]+)"'
                      r'\s*class="feds_link"[^>]*>([^<]+)<span')
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x\s*)?cd([^a-z]|$)", re.I)   # CD, 2CD, CD+DVD... pero no SACD


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def _precio(texto):
    """'1.234,95 €' -> 123495 céntimos."""
    m = re.search(r"([\d.]+),(\d{2})", texto)
    return int(m[1].replace(".", "")) * 100 + int(m[2]) if m else None


class Discmedi:
    NOMBRE = "Discmedi Blau"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()
        self._lock = threading.Lock()
        self._artistas, self._artistas_t = None, 0.0

    def _json(self, url):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT, "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest", "Accept-Encoding": "gzip",
        })
        with urllib.request.urlopen(req, timeout=60) as r:
            datos = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                datos = gzip.decompress(datos)
        return json.loads(datos.decode("utf-8", "replace"))

    def _lista_artistas(self):
        """[(nombre, url del filtro)] de todos los artistas del catálogo."""
        with self._lock:
            if self._artistas is None or time.monotonic() - self._artistas_t > CACHE_SEGUNDOS:
                facetas = self._json(CATALOGO).get("rendered_facets") or ""
                artistas = {url: html.unescape(nombre).strip() for url, nombre in _ARTISTA.findall(facetas)}
                if not artistas:
                    raise ValueError("no se encuentra el filtro de artistas; puede que hayan cambiado la web")
                self._artistas = [(n, u) for u, n in artistas.items()]
                self._artistas_t = time.monotonic()
            return self._artistas

    @staticmethod
    def _productos(fragmento):
        salida = []
        for bloque in fragmento.split('js-product-miniature"')[1:]:
            pid = re.search(r'data-id-product="(\d+)"', bloque)
            enlace = re.search(r'<a href="([^"]+)" title="([^"]*)" class="product_img_link', bloque)
            texto = _texto(bloque)
            artista = re.search(r"Artista/Grupo:\s*(.+?)\s+Formato:", texto)
            formato = re.search(r"Formato:\s*(\S+)", texto)
            precio = re.search(r'class="price[^"]*"[^>]*>([^<]*)<', bloque)
            imagen = re.search(r'<img\s+src="([^"]+)"', bloque)
            sello = re.search(r'class="min-sello"[^>]*>([^<]*)<', bloque)
            if not (pid and enlace and precio):
                continue
            salida.append({
                "id": pid[1],
                "url": enlace[1],
                "titulo": html.unescape(enlace[2]),
                "artista": artista[1] if artista else "",
                "formato": formato[1] if formato else "",
                "precio": _precio(precio[1]),
                "en_stock": "add-to-cart" in bloque or "ajax_add_to_cart" in bloque,
                "imagen": imagen[1] if imagen else None,
                "sello": _texto(sello[1]) if sello else None,
            })
        return salida

    def _del_artista(self, url):
        productos, pagina = [], 1
        while True:
            d = self._json(url if pagina == 1 else f"{url}&page={pagina}")
            productos += self._productos(d.get("rendered_products") or "")
            paginas = (d.get("pagination") or {}).get("pages_count") or 1
            if pagina >= min(paginas, MAX_PAGINAS):
                return productos
            pagina += 1

    def buscar(self, artista, titulo):
        salida, vistos = [], set()
        for nombre, url in self._lista_artistas():
            if not mismo_artista(artista, nombre):
                continue
            for p in self._del_artista(url):
                if p["id"] in vistos or not p["precio"] or not _ES_CD.search(p["formato"]):
                    continue
                if not coincide(artista, titulo, p["artista"] or nombre, p["titulo"]):
                    continue
                vistos.add(p["id"])
                salida.append({
                    "tienda": self.NOMBRE,
                    "producto_id": p["id"],
                    "nombre": f"{p['artista'] or nombre} – {p['titulo']}",
                    "url": p["url"],
                    "precio": p["precio"],
                    "en_stock": p["en_stock"],
                    "formato": p["formato"],
                    "sello": p["sello"],
                    "imagen": p["imagen"],
                })
        return salida


tienda = Discmedi()
