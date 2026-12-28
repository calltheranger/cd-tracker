"""8mm Records: selección de fichas por el mapa del sitio y lectura de la ficha
(JSON-LD con el precio y el stock, formato «1x CD», vinilos fuera). Todo sin red."""
import unittest
import urllib.error
from unittest import mock

from tiendas import ocho_mm

WEB = "https://www.8mm-records.com"
BEN = f"{WEB}/release/4943396348/ben-frost-scope-neglect"
WASP = f"{WEB}/release/2222/ben-frost-the-wasp-factory"
LAUREL = f"{WEB}/release/3333/laurel-aitken-the-high-priest-of-reggae"
KATE = f"{WEB}/release/1111/kate-bush-hounds-of-love"

MAPA = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>{WEB}/</loc><changefreq>weekly</changefreq><priority>0.5</priority></url>
<url><loc>{KATE}</loc></url>
<url><loc>{BEN}</loc></url>
<url><loc>{WASP}</loc></url>
<url><loc>{LAUREL}</loc></url>
</urlset>"""


def ficha(artista, titulo, formato="CD", precio=40, stock="InStock", copias=()):
    """HTML de una ficha de 8mm (recortado de una ficha real). copias: lista de
    (precio, stock) para simular un lanzamiento con varios ejemplares en venta."""
    if copias:
        offers = "[" + ",".join(
            f'{{"price":{p},"availability":"https://schema.org/{s}"}}' for p, s in copias) + "]"
    elif precio is None:
        offers = f'{{"@type":"Offer","priceCurrency":"EUR","availability":"https://schema.org/{stock}"}}'
    else:
        offers = (f'{{"@type":"Offer","price":{precio},"priceCurrency":"EUR",'
                  f'"availability":"https://schema.org/{stock}","url":"{BEN}"}}')
    return f"""<html><body>
<script type="application/ld+json">{{"@context":"https://schema.org","@type":"Product",
 "name":"{artista} - {titulo} | Mute (CDSTUMM503)","mpn":"4943396348",
 "brand":{{"@type":"Brand","name":"Mute"}},"offers":{offers}}}</script>
<div data-testid="item-two-columns-left" class="item-layout release"><div class="content">
 <div class="top"><div class="title">
  <h1><span><a href="/catalogue?artists=3576101&amp;stock=all">{artista}</a></span></h1>
  <h2>{titulo}</h2></div></div>
 <img alt="{artista} - {titulo} | Mute (CDSTUMM503) - main" src="https://static.example/items/4943396348/img.jpg"/>
 <p><span><a href="/catalogue?labels=4&amp;stock=all">Mute</a> (<!-- -->CDSTUMM503<!-- -->) <br/></span></p>
 <div><span><span>1<!-- -->x<!-- --> <!-- -->{formato}</span><span> <!-- -->Album</span></span></div>
 <div data-testid="item-add-to-basket-button" class="buyButton itemButton available">
  <div class="prices"><span>€40.00</span></div><span>Add to basket</span></div>
</div></body></html>"""


FICHA_BEN = ficha("Ben Frost", "Scope Neglect")
FICHA_WASP = ficha("Ben Frost", "The Wasp Factory", formato="Vinyl", precio=30)
FICHA_LAUREL = ficha("Laurel Aitken", "The High Priest Of Reggae", formato="Vinyl", precio=23)


class PruebasOchoMM(unittest.TestCase):
    def setUp(self):
        self.tienda = ocho_mm.OchoMM()

    def paginas(self, extra=()):
        paginas = {ocho_mm.MAPA: MAPA, BEN: FICHA_BEN, WASP: FICHA_WASP,
                   LAUREL: FICHA_LAUREL, KATE: ficha("Kate Bush", "Hounds Of Love")}
        paginas.update(dict(extra))
        return mock.patch.object(self.tienda, "_get", side_effect=lambda u: paginas[u])

    def test_enlaces_de_este_artista(self):
        f = ocho_mm._del_artista
        self.assertTrue(f("Madonna", "madonna-like-a-virgin"))
        self.assertTrue(f("The Bats", "the-bats-corner-coming-up"))
        self.assertTrue(f("The Bats", "bats-live-at-the-windmill"))   # sin «the» en el enlace
        self.assertTrue(f("X-Ray Spex", "x-ray-spex-germfree-adolescents"))
        # Sin nombre útil («!!!»): no se puede localizar en los enlaces, no saldrá nada
        self.assertFalse(f("!!!", "kate-bush-hounds-of-love"))
        self.assertFalse(f("Kate Bush", "bush-sixteen-stone"))        # «kate bush» no está entero
        # Un artista dentro del nombre de otro (Bush / Kate Bush) se pasa: coincide() lo rechaza
        self.assertTrue(f("Bush", "kate-bush-hounds-of-love"))

    def test_palabras_del_titulo_en_el_enlace(self):
        p = ocho_mm._con_palabras
        self.assertTrue(p(["scope", "neglect"], "ben-frost-scope-neglect"))
        self.assertFalse(p(["scope", "neglect"], "ben-frost-the-wasp-factory"))
        self.assertFalse(p(["love"], "sarah-vaughan-lover-man"))   # palabras enteras, no prefijos

    def test_ficha_cd(self):
        with self.paginas():
            f = self.tienda._ficha(BEN)
        self.assertEqual(f["artista"], "Ben Frost")
        self.assertEqual(f["titulo"], "Scope Neglect")
        self.assertEqual(f["precio"], 4000)
        self.assertTrue(f["en_stock"])
        self.assertEqual(f["formato"], "CD")
        self.assertEqual(f["sello"], "Mute")
        self.assertEqual(f["imagen"], "https://static.example/items/4943396348/img.jpg")

    def test_los_vinilos_no_cuentan(self):
        with self.paginas():
            self.assertIsNone(self.tienda._ficha(LAUREL))

    def test_varias_copias_se_queda_con_la_mas_barata(self):
        """Un lanzamiento con varios ejemplares: se toma la más barata y basta con
        que haya una en stock."""
        with self.paginas([(BEN, ficha("Ben Frost", "Scope Neglect",
                                       copias=[(40, "InStock"), (35, "OutOfStock")]))]):
            f = self.tienda._ficha(BEN)
        self.assertEqual(f["precio"], 3500)
        self.assertTrue(f["en_stock"])

    def test_ficha_sin_precio_no_cuenta(self):
        with self.paginas([(BEN, ficha("Ben Frost", "Scope Neglect", precio=None))]):
            self.assertIsNone(self.tienda._ficha(BEN))

    def test_ficha_retirada_404(self):
        def error(u):
            raise urllib.error.HTTPError(u, 404, "Not Found", {}, None)
        with mock.patch.object(self.tienda, "_get", side_effect=error):
            self.assertIsNone(self.tienda._ficha(BEN))   # retirada: como si no estuviera

    def test_ficha_error_diferente_se_propaga(self):
        def error(u):
            raise urllib.error.HTTPError(u, 500, "Server Error", {}, None)
        with mock.patch.object(self.tienda, "_get", side_effect=error):
            with self.assertRaises(urllib.error.HTTPError):
                self.tienda._ficha(BEN)

    def test_buscar(self):
        with self.paginas():
            ofertas = self.tienda.buscar("Ben Frost", "Scope Neglect")
        self.assertEqual(len(ofertas), 1)
        o = ofertas[0]
        self.assertEqual(o["tienda"], "8mm Records")
        self.assertEqual(o["producto_id"], "4943396348")
        self.assertEqual(o["nombre"], "Ben Frost – Scope Neglect")
        self.assertEqual(o["precio"], 4000)
        self.assertTrue(o["en_stock"])
        self.assertEqual(o["formato"], "CD")
        self.assertEqual(o["sello"], "Mute")
        self.assertEqual(o["url"], BEN)

    def test_buscar_sin_abrir_fichas_de_otros_titulos(self):
        """La ficha de otro disco del mismo artista ni siquiera se abre: el enlace
        no trae las palabras del título buscado."""
        with self.paginas() as get:
            ofertas = self.tienda.buscar("Ben Frost", "Scope Neglect")
            urls = [c.args[0] for c in get.call_args_list]
        self.assertEqual(len(ofertas), 1)
        self.assertEqual(urls, [ocho_mm.MAPA, BEN])   # la del Wasp Factory, ni abierta

    def test_buscar_vinilo_del_mismo_artista(self):
        with self.paginas() as get:
            self.assertEqual(self.tienda.buscar("Laurel Aitken", "The High Priest Of Reggae"), [])
            urls = [c.args[0] for c in get.call_args_list]
        self.assertEqual(urls, [ocho_mm.MAPA, LAUREL])   # se abrió, pero es vinilo

    def test_buscar_coincide_rechaza_a_otro_artista(self):
        """'Bush' cae en el enlace de Kate Bush: se abre la ficha, pero coincide() la rechaza."""
        with self.paginas() as get:
            self.assertEqual(self.tienda.buscar("Bush", "Hounds Of Love"), [])
            urls = [c.args[0] for c in get.call_args_list]
        self.assertEqual(urls, [ocho_mm.MAPA, KATE])


if __name__ == "__main__":
    unittest.main()
