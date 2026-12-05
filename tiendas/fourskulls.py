"""Four Skulls (Madrid) — WooCommerce. Punk, metal, rap, rock.

Categoría CD (8834), nombres tipo 'Death – Vivus!'. Muchos discos se venden
en CD y vinilo como un solo producto con «variantes»: entonces el precio y el
stock del producto son los de cualquiera de ellas, así que se pide aparte la
variante CD (una petición más, solo si el disco coincide). Si no tiene
variante CD, no se devuelve. No publica el sello.
robots.txt no bloquea la API. 2 s entre peticiones.
"""
from .woocommerce import TiendaWoo


def separar(nombre):
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            artista, titulo = nombre.split(sep, 1)
            return artista.strip(), titulo.strip()
    return "", nombre.strip()


def _es_cd(variante):
    return any(a.get("name", "").lower() == "formato" and a.get("value", "").lower() == "cd"
               for a in variante.get("attributes", []))


class FourSkulls(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Four Skulls", web="https://fourskulls.es", categoria_cd=8834,  # CD
                         separar=separar, formato=lambda p, n: "CD")

    def _filtrar(self, productos, artista, titulo):
        ofertas = super()._filtrar(productos, artista, titulo)
        por_id = {str(p["id"]): p for p in productos}
        salida, variantes = [], {}
        for o in ofertas:
            p = por_id[o["producto_id"]]
            if p.get("type") != "variable":
                salida.append(o)
                continue
            for v in p.get("variations", []):
                if _es_cd(v):
                    variantes[v["id"]] = o
        if variantes:
            for v in self._get({"include": ",".join(map(str, variantes)), "type": "variation", "per_page": 100}):
                o = dict(variantes[v["id"]])
                precios = v["prices"]
                o["precio"] = int(precios["price"]) * 10 ** (2 - int(precios.get("currency_minor_unit", 2)))
                o["en_stock"] = bool(v.get("is_in_stock"))
                o["producto_id"] = str(v["id"])
                o["url"] = v.get("permalink") or o["url"]
                if o["precio"] > 0:
                    salida.append(o)
        return salida


tienda = FourSkulls()
