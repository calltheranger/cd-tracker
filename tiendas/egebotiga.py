"""El Genio Equivocado (egebotiga.com; antes «Egebotiga») — nombres tipo 'Brian Eno «Here Come The Warm Jets» CD'.
No publica el sello; el formato es el texto que va tras el título."""
import re

from .woocommerce import TiendaWoo

_PATRON = re.compile(r"^(?P<artista>.*?)\s*«(?P<titulo>.*)»\s*(?P<formato>.*)$")


def separar(nombre):
    m = _PATRON.match(nombre)
    if not m:
        return "", nombre.strip()
    return m["artista"].strip(), m["titulo"].strip()


def formato(producto, nombre):
    m = _PATRON.match(nombre)
    return (m["formato"].strip() or None) if m else None


tienda = TiendaWoo(
    nombre="El Genio Equivocado",
    web="https://egebotiga.com",
    categoria_cd=74,  # Formato > Compact Disc
    separar=separar,
    formato=formato,
)
