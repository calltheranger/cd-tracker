"""Tremolo Discos (A Coruña) — WooCommerce.

Solo tiene unos 550 CDs, y su buscador busca la frase exacta ('Vol.II' no
encuentra 'Vol. II'), así que en lugar de buscar disco a disco se descarga la
categoría CD entera (6 peticiones de 100) una vez por actualización y se
busca en local.

Nombres tipo 'NADA SURF – YOU KNOW WHO YOU ARE', pero a veces al revés:
'Vol. II – Angine De Poitrine'. Se prueban las dos lecturas.
No publica el sello ni el formato exacto: todo lo de la categoría CD es CD.
"""
import threading
import time

from .woocommerce import TiendaWoo

CACHE_SEGUNDOS = 20 * 60


def separar(nombre):
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            a, b = (x.strip() for x in nombre.split(sep, 1))
            return [(a, b), (b, a)]
    return [("", nombre.strip())]


class Tremolo(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Tremolo Discos", web="https://tremolodiscos.com", categoria_cd=32,  # CD
                         separar=separar, formato=lambda p, n: "CD")
        self._lock = threading.Lock()
        self._todos, self._todos_t = None, 0.0

    def _catalogo(self):
        with self._lock:
            if self._todos is None or time.monotonic() - self._todos_t > CACHE_SEGUNDOS:
                todos, pagina = [], 1
                while True:
                    lote = self._get({"category": self.categoria_cd, "per_page": self.POR_PAGINA, "page": pagina})
                    todos += lote
                    if len(lote) < self.POR_PAGINA:
                        break
                    pagina += 1
                self._todos, self._todos_t = todos, time.monotonic()
            return self._todos

    def buscar(self, artista, titulo):
        return self._filtrar(self._catalogo(), artista, titulo)


tienda = Tremolo()
