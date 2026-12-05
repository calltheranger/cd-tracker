"""Vinylora (Vitoria) — WooCommerce. Mucho de segunda mano.

Su robots.txt pide 10 s entre peticiones (Crawl-delay: 10): aquí se respeta,
así que esta tienda va más despacio que las demás (unos 10-20 s por disco).

La categoría CD (21) tiene subcategorías «Nuevo» (206, 402) y «Segunda mano»
(207, 401); los de segunda mano se marcan en el formato. Los nombres se
escriben de varias formas: 'The Cure – The Cure (CD, Album, Enh)',
'The Cure–Galore (The Singles 1987-1997) CD', 'Cure-Paris CD'. Con un guion
sin espacios no se sabe si es parte del nombre ('Jay-Z'), así que se prueban
todos los cortes posibles. No publica el sello.
"""
import re
import time

from .woocommerce import TiendaWoo

CRAWL_DELAY = 10
CD = 21
SEGUNDA_MANO = {207, 401}
# Formato al final: '(CD, Album, Enh)' o 'CD', '2CD', 'CDSG', 'CD+DVD'...
_FORMATO = re.compile(r"\s*(?:\(([^()]*\bCD[^()]*)\)|\b((?:\d+\s*x?\s*)?CD[A-Z]*(?:\s*\+\s*\w+)?))\s*$", re.I)


def _sin_formato(nombre):
    return _FORMATO.sub("", nombre).strip()


def separar(nombre):
    n = _sin_formato(nombre)
    for sep in (" – ", " — ", " - ", "–", "—"):
        if sep in n:
            artista, titulo = n.split(sep, 1)
            return artista.strip(), titulo.strip()
    cortes = [(n[:m.start()].strip(), n[m.end():].strip()) for m in re.finditer("-", n)]
    return cortes or [("", n)]


def formato(producto, nombre):
    m = _FORMATO.search(nombre)
    f = (m[1] or m[2]).strip() if m else "CD"
    if any(c.get("id") in SEGUNDA_MANO for c in producto.get("categories", [])):
        f += " (2ª mano)"
    return f


class Vinylora(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Vinylora", web="https://vinylora.com", categoria_cd=CD,
                         separar=separar, formato=formato)
        self.ids_cd |= {206, 402} | SEGUNDA_MANO

    def _get(self, params):
        espera = CRAWL_DELAY - (time.monotonic() - self._ultima_peticion)
        if espera > 0:
            time.sleep(espera)
        return super()._get(params)


tienda = Vinylora()
