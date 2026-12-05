"""Revólver Records — nombres tipo 'RADIOHEAD – OK COMPUTER'.
Formato y sello vienen como atributos del producto."""
from .woocommerce import TiendaWoo, atributo


def separar(nombre):
    """'RADIOHEAD – OK COMPUTER' -> ('RADIOHEAD', 'OK COMPUTER')"""
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            artista, titulo = nombre.split(sep, 1)
            return artista.strip(), titulo.strip()
    return "", nombre.strip()


tienda = TiendaWoo(
    nombre="Revólver Records",
    web="https://www.revolverrecords.es",
    categoria_cd=68,
    separar=separar,
    formato=lambda p, n: atributo(p, "pa_formato"),
    sello=lambda p, n: atributo(p, "pa_sello"),
)
