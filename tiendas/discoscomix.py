"""Discos Comix (Murcia) — WooCommerce. Sobre todo segunda mano.

Todo (unos 111.000 discos de todos los formatos) está en una sola categoría,
«Discos». El formato va en el atributo «Formato Discos» (pa_formato-discos;
CD = término 167), y la API permite filtrar por él al buscar, así que solo
llegan CDs. El estado del disco y de la funda va en otros dos atributos, con
la escala de Discogs ('Near Mint (NM or M-)'...); se muestra en el formato.

Nombres tipo 'R.E.M. – Murmur (CD)'. Cada ejemplar es un producto distinto:
si tienen cuatro copias del mismo disco salen las cuatro.
"""
import re

from .woocommerce import TiendaWoo, atributo

TERMINO_CD = 167
_FORMATO_FINAL = re.compile(r"\s*\((?:\d+\s*x\s*)?CDs?[^()]*\)\s*$", re.I)


def separar(nombre):
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            artista, titulo = nombre.split(sep, 1)
            return artista.strip(), _FORMATO_FINAL.sub("", titulo).strip()
    return "", _FORMATO_FINAL.sub("", nombre).strip()


def _nota(estado):
    """'Near Mint (NM or M-)' -> 'NM'; 'Mint (M)' -> 'M'."""
    if not estado:
        return None
    m = re.search(r"\(([^()]+)\)", estado)
    return (m[1].split(" or ")[0] if m else estado).strip()


def formato(producto, nombre):
    f = atributo(producto, "pa_formato-discos") or "CD"
    disco = _nota(atributo(producto, "pa_estado-soporte-discos"))
    funda = _nota(atributo(producto, "pa_estado-funda-discos"))
    estado = ", ".join(x for x in (f"disco {disco}" if disco else "", f"funda {funda}" if funda else "") if x)
    return f"{f} ({estado})" if estado else f


class DiscosComix(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Discos Comix", web="https://discoscomix.com", categoria_cd=19,  # Discos
                         separar=separar, formato=formato)
        # La API no trae las categorías de cada producto; el filtro de CD ya va en la búsqueda.
        self.comprobar_categoria = False

    def _buscar_api(self, texto):
        return self._get({"search": texto, "per_page": self.POR_PAGINA,
                          "attributes[0][attribute]": "pa_formato-discos",
                          "attributes[0][term_id]": TERMINO_CD})


tienda = DiscosComix()
