"""Discos Marcapasos (Granada) — web propia.

Su robots.txt no prohíbe el buscador. Búsqueda: /busqueda/?query=<texto>
(sin apóstrofos ni barras, que le hacen dar error).
Da una tabla de 30 filas por página con artista ('CURE, THE'), título,
stock ('Sin stock' si no hay), formato ('CD', 'Vinilo LP', 'Casete'...) y
precio ('15.5 €'). Vinilos y CDs salen mezclados: se quedan los CDs.

Se busca por el título (como en las tiendas WooCommerce) y, si llena la
página, además por artista + título. Las páginas siguientes no se piden: la
tienda guarda la búsqueda en la sesión y su enlace no lleva el texto. 2 s entre
peticiones.
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.discosmarcapasos.com"
POR_PAGINA = 30
_FILA = re.compile(r'<tr class="(?:odd|even)">(.*?)</tr>', re.S)
_CELDA = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x\s*)?cd([^a-z]|$)", re.I)   # CD, 2CD, CD+DVD... pero no CDr ni SACD


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def artista_normal(artista):
    """'CURE, THE' -> 'THE CURE'; 'PRICE, SIMON' se queda igual (solo artículos)."""
    m = re.match(r"^(.*),\s*(THE|LOS|LAS|EL|LA|LES|ELS)$", artista.strip(), re.I)
    return f"{m[2]} {m[1]}" if m else artista.strip()


def _precio(texto):
    m = re.search(r"(\d+)(?:[.,](\d{1,2}))?", texto or "")
    return int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else None


class Marcapasos:
    NOMBRE = "Discos Marcapasos"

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
        # Con apóstrofos o barras su buscador da error 500: se quitan
        texto = " ".join(re.sub(r"[^\w.]+", " ", texto).split())
        h = self._html("/busqueda/?" + urllib.parse.urlencode({"query": texto}))
        productos = []
        for fila in _FILA.findall(h):
            celdas = _CELDA.findall(fila)
            enlace = re.search(r'href="(/articulo/(\d+)/[^"]*)"', fila)
            if len(celdas) < 6 or not enlace:
                continue
            imagen = re.search(r'data-preload-img="([^"]+)"', fila) or re.search(r'<img[^>]*src="(/media/[^"]+)"', fila)
            productos.append({
                "id": enlace[2],
                "ruta": html.unescape(enlace[1]),
                "artista": artista_normal(_texto(celdas[1])),
                "titulo": _texto(celdas[2]),
                "en_stock": "Sin stock" not in celdas[3],
                "formato": _texto(celdas[4]),
                "precio": _precio(_texto(celdas[5])),
                "imagen": WEB + imagen[1] if imagen else None,
            })
        return productos

    def buscar(self, artista, titulo):
        productos = self._buscar(titulo)
        if len(productos) >= POR_PAGINA:  # título muy corriente: que no se pierda entre otros
            productos += self._buscar(f"{artista} {titulo}")
        salida, vistos = [], set()
        for p in productos:
            if p["id"] in vistos or not p["precio"] or not _ES_CD.search(p["formato"]):
                continue
            if not coincide(artista, titulo, p["artista"], p["titulo"]):
                continue
            vistos.add(p["id"])
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": p["id"],
                "nombre": f"{p['artista']} – {p['titulo']}",
                "url": WEB + p["ruta"],
                "precio": p["precio"],
                "en_stock": p["en_stock"],
                "formato": p["formato"],
                "sello": None,
                "imagen": p["imagen"],
            })
        return salida


tienda = Marcapasos()
