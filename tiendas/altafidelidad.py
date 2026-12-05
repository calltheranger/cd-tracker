"""Alta Fidelidad (discosaltafidelidad.es, Oviedo) — WooCommerce.

Nombres tipo 'Fontaines D.C. | Romance (Cd)': artista | título (formato).
La categoría CDs (1145) tiene subcategorías por estilo, y dentro «Nuevos» y
«2ª Mano»; muchos CDs están solo en la subcategoría, no en CDs. La API ya
incluye las subcategorías al filtrar por CDs, y aquí se aceptan todas las del
árbol (se leen de la API una vez). Los de segunda mano se marcan en el formato.
"""
import json
import re
import threading
import urllib.request

from . import USER_AGENT
from .woocommerce import TiendaWoo

WEB = "https://discosaltafidelidad.es"
CDS = 1145
_FORMATO = re.compile(r"\s*\(([^()]*\b(?:cd|vinilo|lp)\b[^()]*)\)\s*$", re.I)


def separar(nombre):
    artista, sep, titulo = nombre.partition("|")
    if not sep:
        return "", nombre.strip()
    return artista.strip(), _FORMATO.sub("", titulo).strip()


def formato(producto, nombre):
    m = _FORMATO.search(nombre)
    f = m[1].strip() if m else "CD"
    f = re.sub(r"\bcd\b", "CD", f, flags=re.I)
    if any("segunda-mano" in (c.get("slug") or "") for c in producto.get("categories", [])):
        f += " (2ª mano)"
    return f


class AltaFidelidad(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Alta Fidelidad", web=WEB, categoria_cd=CDS,
                         separar=separar, formato=formato)
        self._lock = threading.Lock()
        self._arbol_leido = False

    def _leer_arbol(self):
        """Añade a ids_cd todas las subcategorías de CDs."""
        with self._lock:
            if self._arbol_leido:
                return
            req = urllib.request.Request(f"{WEB}/wp-json/wc/store/v1/products/categories?per_page=100",
                                         headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                cats = json.load(r)
            hijos = {}
            for c in cats:
                hijos.setdefault(c["parent"], []).append(c["id"])
            pila = [CDS]
            while pila:
                i = pila.pop()
                self.ids_cd.add(i)
                pila += hijos.get(i, [])
            self._arbol_leido = True

    def buscar(self, artista, titulo):
        self._leer_arbol()
        return super().buscar(artista, titulo)


tienda = AltaFidelidad()
