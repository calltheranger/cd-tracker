"""La Metralleta (Madrid) — Odoo. Sobre todo segunda mano.

Su robots.txt no pone restricciones. No tiene API pública: se lee el HTML.

- Búsqueda:  /shop/category/cds-49?search=<texto>   (solo la categoría de CDs)
  Nombres tipo 'THE CURE - PARIS - CD': artista - título - formato. Trae el
  precio, pero no el estado del ejemplar.
- Ficha:     /shop/cds-49/<ref>-<slug>   trae el estado del disco y de la
  carátula ('Como nuevo', 'Muy bueno'...), el sello y la disponibilidad.
  Solo se abren las fichas de los CDs que coinciden con un disco de tu lista.

Se busca por el título (como en las tiendas WooCommerce: con artista + título
el buscador falla más), y si llena la primera página se busca además
artista + título. Cada copia es un producto distinto: si tienen dos
ejemplares del mismo disco salen los dos. 2 s entre peticiones.
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.lametralleta.com"
CATEGORIA = "/shop/category/cds-49"
_TARJETA = re.compile(r'<form role="article" class="oe_product_cart[^"]*"[^>]*aria-label="([^"]*)"(.*?)</form>', re.S)


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def separar(nombre):
    """'THE CURE - PARIS - CD' -> ('THE CURE', 'PARIS', 'CD')."""
    partes = [p.strip() for p in nombre.split(" - ")]
    if len(partes) < 3:
        return "", nombre.strip(), ""
    return partes[0], " - ".join(partes[1:-1]), partes[-1]


def _precio(texto):
    m = re.search(r"([\d.]+),(\d{2})", texto or "")
    return int(m[1].replace(".", "")) * 100 + int(m[2]) if m else None


class LaMetralleta:
    NOMBRE = "La Metralleta"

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
        """(productos de la primera página, hay más páginas)."""
        h = self._html(CATEGORIA + "?" + urllib.parse.urlencode({"search": texto}))
        productos = []
        for nombre, cuerpo in _TARJETA.findall(h):
            enlace = re.search(r'href="(/shop/[^"]+)"', cuerpo)
            precio = re.search(r'oe_currency_value">([^<]*)<', cuerpo)
            imagen = re.search(r'<img src="([^"]+)"', cuerpo)
            if not (enlace and precio):
                continue
            productos.append({
                "nombre": html.unescape(nombre),
                "ruta": html.unescape(enlace[1]),
                "precio": _precio(precio[1]),
                "imagen": WEB + html.unescape(imagen[1]) if imagen else None,
            })
        return productos, f'{CATEGORIA}/page/2' in h

    def _ficha(self, ruta):
        h = self._html(ruta)
        t = _texto(re.sub(r"<script.*?</script>|<style.*?</style>", "", h, flags=re.S))
        disco = re.search(r"Estado disco:\s*(.+?)\s+Estado carátula:", t)
        caratula = re.search(r"Estado carátula:\s*(.+?)\s+¿Qué significa\?", t)
        sello = re.search(r"Edición:\s*([^·]+?)\s*·", t)
        disponible = re.search(r'"availability":\s*"https?://schema\.org/(\w+)"', h)
        return {
            "estado": f"disco {disco[1].lower()}, carátula {caratula[1].lower()}" if disco and caratula else None,
            "sello": sello[1].strip() if sello else None,
            "en_stock": disponible[1] in ("InStock", "LimitedAvailability") if disponible else True,
        }

    def buscar(self, artista, titulo):
        productos, mas = self._buscar(titulo)
        if mas:  # título muy corriente: que no se pierda entre otros
            productos += self._buscar(f"{artista} {titulo}")[0]
        salida, vistas = [], set()
        for p in productos:
            if p["ruta"] in vistas or not p["precio"]:
                continue
            vistas.add(p["ruta"])
            art_p, tit_p, formato = separar(p["nombre"])
            if not coincide(artista, titulo, art_p, tit_p):
                continue
            f = self._ficha(p["ruta"])
            ref = re.search(r"/(\d+)-", p["ruta"])
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": ref[1] if ref else p["ruta"],
                "nombre": f"{art_p} – {tit_p}",
                "url": WEB + p["ruta"],
                "precio": p["precio"],
                "en_stock": f["en_stock"],
                "formato": (formato or "CD") + (f" (2ª mano: {f['estado']})" if f["estado"] else ""),
                "sello": f["sello"],
                "imagen": p["imagen"],
            })
        return salida


tienda = LaMetralleta()
