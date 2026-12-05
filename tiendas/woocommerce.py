"""Recolector común para tiendas hechas con WooCommerce.

Usa la API pública de la tienda (/wp-json/wc/store/v1/products), la misma
que alimenta su web, filtrando por la categoría de CD. Se hace una búsqueda
por disco (por el título; ver buscar) y, si no sale nada, otra por el
artista. Nunca se recorre el catálogo entero.

Cada tienda solo tiene que indicar su dirección, su categoría de CD y cómo
escribe los nombres de los productos. Ver revolver.py o egebotiga.py.
"""
import html
import json
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide


def atributo(producto, taxonomia):
    """Valor de un atributo de WooCommerce (p. ej. 'pa_formato'), o None."""
    for a in producto.get("attributes", []):
        if a.get("taxonomy") == taxonomia:
            return ", ".join(t["name"] for t in a.get("terms", [])) or None
    return None


class TiendaWoo:
    def __init__(self, nombre, web, categoria_cd, separar, formato=None, sello=None):
        """
        nombre:       nombre visible de la tienda
        web:          p. ej. "https://www.revolverrecords.es"
        categoria_cd: id numérico de la categoría de CD en la tienda
        separar:      función nombre_producto -> (artista, título)
        formato:      función (producto, nombre) -> texto del formato, opcional
        sello:        función (producto, nombre) -> texto del sello, opcional
        """
        self.NOMBRE = nombre
        self.api = web.rstrip("/") + "/wp-json/wc/store/v1/products"
        self.categoria_cd = int(categoria_cd)
        self.ids_cd = {self.categoria_cd}   # una tienda con subcategorías de CD puede ampliarlo
        self.comprobar_categoria = True     # False si la tienda filtra los CDs de otra forma
        self.separar = separar
        self.formato = formato or (lambda p, n: None)
        self.sello = sello or (lambda p, n: None)
        self._ultima_peticion = 0.0

    def _get(self, params):
        # La pausa cuenta desde que empezó la petición anterior (siempre una sola a
        # la vez y ≥2 s entre inicios): así no se suma pausa + tiempo de respuesta.
        espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
        if espera > 0:
            time.sleep(espera)
        self._ultima_peticion = time.monotonic()
        url = self.api + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    POR_PAGINA = 100

    def _buscar_api(self, texto):
        return self._get({"search": texto, "category": self.categoria_cd, "per_page": self.POR_PAGINA})

    def buscar(self, artista, titulo):
        # Se busca por el título: el buscador de WordPress falla con algunas
        # combinaciones artista + título ('R.E.M. Murmur', 'The Slits Cut',
        # 'Flea Honora'... dan 0 aunque el disco está), y el artista se comprueba
        # después en local. Normalmente es una sola petición; solo si el título es
        # tan corriente que llena la página ('Blue', 'Album') se busca además
        # artista + título, para no perder el disco entre otros cien.
        productos = self._buscar_api(titulo)
        if len(productos) >= self.POR_PAGINA:
            vistos = {p["id"] for p in productos}
            productos += [p for p in self._buscar_api(f"{artista} {titulo}") if p["id"] not in vistos]
        encontrados = self._filtrar(productos, artista, titulo)
        if not encontrados:
            # El buscador busca la frase exacta: si la tienda escribe el título de
            # otra forma ('Vol. II' / 'Vol.II'), no sale. Se prueba con el artista.
            encontrados = self._filtrar(self._buscar_api(artista), artista, titulo)
        return encontrados

    def _filtrar(self, productos, artista, titulo):
        salida = []
        for p in productos:
            if self.comprobar_categoria and not any(c.get("id") in self.ids_cd for c in p.get("categories", [])):
                continue
            nombre = html.unescape(p["name"])
            partes = self.separar(nombre)
            # separar puede dar varias lecturas posibles [(artista, título), ...]
            # (p. ej. una tienda que a veces pone el título delante): basta una.
            if not any(coincide(artista, titulo, a, t) for a, t in
                       (partes if isinstance(partes, list) else [partes])):
                continue
            imagenes = p.get("images") or []
            precios = p["prices"]
            divisor = 10 ** (2 - int(precios.get("currency_minor_unit", 2)))
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": str(p["id"]),
                "nombre": nombre,
                "url": p["permalink"],
                "precio": int(precios["price"]) * divisor,
                "en_stock": bool(p.get("is_in_stock")),
                "formato": self.formato(p, nombre),
                "sello": self.sello(p, nombre),
                "imagen": (imagenes[0].get("thumbnail") or imagenes[0].get("src")) if imagenes else None,
            })
        return salida
