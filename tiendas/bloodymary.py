"""Bloody Mary (Irún) — tienda propia sobre WordPress. Garage, punk, 60's, power pop...

Su robots.txt solo prohíbe /wp-admin/. El buscador de /tienda/ es un
formulario (POST) con el texto y el formato (tipo[]=CD), y busca el texto
como frase en el intérprete, el título o la discográfica, por separado:
'cure songs of a lost world' no da nada, 'songs of a lost world' sí. Por eso
se busca por el título y, si no sale el disco, por el artista.

Da una tabla de 20 filas con formato, intérprete ('CURE', sin «The»), título,
discográfica y precio. Las páginas siguientes (/tienda/20, /tienda/40...)
dependen de la sesión, así que se guarda su cookie durante cada búsqueda.
Solo se listan los discos que se pueden comprar (agotados no aparecen) y no
hay página por producto ni portadas: el enlace lleva a la tienda.
2 s entre peticiones.
"""
import html
import http.cookiejar
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.bloodymary.biz"
POR_PAGINA = 20
MAX_PAGINAS = 5
_FILA = re.compile(r'<tr id="product-(\d+)"(.*?)</tr>', re.S)
_CELDA = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def _precio(texto):
    m = re.search(r"([\d.]+),(\d{2})", texto or "")
    return int(m[1].replace(".", "")) * 100 + int(m[2]) if m else None


class BloodyMary:
    NOMBRE = "Bloody Mary"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()

    def _html(self, abridor, url, datos=None):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        cuerpo = urllib.parse.urlencode(datos).encode() if datos else None
        req = urllib.request.Request(url, data=cuerpo, headers={"User-Agent": USER_AGENT})
        with abridor.open(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    @staticmethod
    def _filas(h):
        productos = []
        for pid, fila in _FILA.findall(h):
            celdas = [_texto(c) for c in _CELDA.findall(fila)]
            # formato, intérprete, título (+ versión móvil), discográfica, precio
            titulo = re.search(r'<strong class="h6[^"]*">(.*?)</strong>', fila, re.S)
            if len(celdas) < 5 or not titulo:
                continue
            productos.append({
                "id": pid,
                "formato": celdas[0],
                "artista": celdas[1],
                "titulo": _texto(titulo[1]),
                "sello": celdas[3] or None,
                "precio": _precio(celdas[-1]),
            })
        return productos

    def _buscar(self, texto):
        abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        h = self._html(abridor, f"{WEB}/tienda/", {"descripcion": texto, "tipo[]": "CD", "buscar": "Buscar"})
        productos = self._filas(h)
        pagina = 1
        while len(productos) >= pagina * POR_PAGINA and pagina < MAX_PAGINAS \
                and f"/tienda/{pagina * POR_PAGINA}\"" in h:
            h = self._html(abridor, f"{WEB}/tienda/{pagina * POR_PAGINA}")
            productos += self._filas(h)
            pagina += 1
        return productos

    def _filtrar(self, productos, artista, titulo):
        salida, vistos = [], set()
        for p in productos:
            if p["id"] in vistos or not p["precio"] or not coincide(artista, titulo, p["artista"], p["titulo"]):
                continue
            vistos.add(p["id"])
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": p["id"],
                "nombre": f"{p['artista']} – {p['titulo']}",
                "url": f"{WEB}/tienda/",
                "precio": p["precio"],
                "en_stock": True,
                "formato": p["formato"],
                "sello": p["sello"],
                "imagen": None,
            })
        return salida

    def buscar(self, artista, titulo):
        salida = self._filtrar(self._buscar(titulo), artista, titulo)
        if not salida:
            # Busca la frase exacta: 'Vol.II' no encuentra 'Vol. II'. Se prueba con el artista.
            salida = self._filtrar(self._buscar(artista), artista, titulo)
        return salida


tienda = BloodyMary()
