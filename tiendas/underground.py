"""Underground (Cáceres) — WooCommerce (undergroundrecordshop.es).

Su web no tiene una categoría de CDs: las categorías son géneros musicales
(Rock, Metal, Indie...) y el formato va en un atributo («Formato»: CD,
Vinilo, DVD...), el mismo que alimenta el filtro «filter_formato=cd» de su
web. La API de WooCommerce no filtra por atributo, así que se busca cada
disco con el buscador de la tienda y el atributo se comprueba en local
(como el «type» de Música Autónoma).

Los nombres traen HTML: '<strong>Anthrax</strong> <br>State of Euphoria</br>
(CD)'. Se limpian a 'Anthrax – State of Euphoria (CD)': el artista y el
título salen de ahí, y el formato de la oferta es el del paréntesis ('CD',
'2CD', 'CD-EP', 'CD/DVD'...). Si el nombre no lo trae (o solo dice el
formato, como 'Dire Straits – (CD)'), se usa el atributo. No publica el
sello. 2 s entre peticiones.
"""
import html
import re

from .woocommerce import TiendaWoo, atributo

WEB = "https://undergroundrecordshop.es"
# El formato del disco va al final del nombre: '(CD)', '(2CD)', '(CD-EP)'...
_SUFIJO = re.compile(r"\(([^()]*)\)\s*$")


def limpiar(nombre):
    """'<strong>Anthrax</strong> <br>State of Euphoria</br> (CD)' ->
    'Anthrax – State of Euphoria (CD)'. El artista y el título vienen
    separados en el HTML (negrita y salto de línea): se unen con « – »
    y se quita el resto de etiquetas."""
    nombre = html.unescape(nombre)
    nombre = nombre.replace("</strong>", "") \
                   .replace("<br>", " – ").replace("<br/>", " – ") \
                   .replace("</br>", "")
    return " ".join(re.sub(r"<[^>]*>", " ", nombre).split())


def separar(nombre):
    """'Anthrax – State of Euphoria (CD)' -> ('Anthrax', 'State of Euphoria (CD)').

    Los discos homónimos no escriben el título: la ficha es 'Dire Straits – (CD)'
    (el título es solo el formato). También se prueba con el nombre del grupo,
    que es el del disco: 'Dire Straits' se busca como 'Dire Straits'."""
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            artista, titulo = nombre.split(sep, 1)
            break
    else:
        return "", nombre.strip()
    artista, titulo = artista.strip(), titulo.strip()
    if _SUFIJO.search(titulo) and not _SUFIJO.sub("", titulo).strip():
        return [(artista, titulo), (artista, artista)]
    return (artista, titulo)


def formato(producto, nombre):
    """'Anthrax – State of Euphoria (CD)' -> 'CD'; '... (2CD)' -> '2CD'.
    Si el nombre no trae el formato entre paréntesis, el atributo «Formato»
    ('CD', 'Vinilo'...)."""
    m = _SUFIJO.search(nombre)
    if m and m[1].strip():
        return m[1].strip()
    return atributo(producto, "pa_formato") or None


class Underground(TiendaWoo):
    def __init__(self):
        super().__init__(nombre="Underground", web=WEB, categoria_cd=0,
                         separar=separar, formato=formato)
        self.comprobar_categoria = False  # sin categoría de CD: se mira el atributo

    def _buscar_api(self, texto):
        # Sin «category»: las categorías de la tienda son géneros musicales y
        # no hay ninguna de CD (y «category=0» hace que la API no devuelva nada).
        return self._get({"search": texto, "per_page": self.POR_PAGINA})

    def _filtrar(self, productos, artista, titulo):
        # Solo los CDs, por el atributo «Formato» ('CD', 'Vinilo'...); los packs
        # con más cosas ('CD/DVD', 'LP+CD') traen CD entre sus formatos.
        cds = []
        for p in productos:
            if "CD" not in (atributo(p, "pa_formato") or "").split(", "):
                continue
            p = dict(p)
            p["name"] = limpiar(p["name"])
            cds.append(p)
        return super()._filtrar(cds, artista, titulo)


tienda = Underground()
