"""Música Autónoma: búsqueda por suggest.json de Shopify y lectura del título
(artista – título, formato como campo, segunda mano). Todo sin red, con
respuestas reales capturadas de la web."""
import unittest
from unittest import mock

from tiendas import musica_autonoma

GORILLA = {
    "id": 10212716478791,
    "title": "Gorilla Biscuits – Gorilla Biscuits - CD - 2024 - Revelation Records – "
             "Revelation: 4 - NUEVO / PRECINTADO - NEW / SEALED.",
    "type": "CD", "price": "16.99", "available": True, "vendor": "MÚSICA AUTÓNOMA",
    "handle": "gorilla-biscuits-gorilla-biscuits-cd-2024-revelation-records-revelation-4-nuevo-precintado-new-sealed",
    "url": "/products/gorilla-biscuits-gorilla-biscuits-cd-2024-revelation-records-revelation-4-"
           "nuevo-precintado-new-sealed?_pos=1&_psq=gorilla+biscuits&_psid=5f9c0bd84&_ss=e",
    "image": "https://cdn.shopify.com/s/files/1/0805/0475/0407/files/aaa.jpg?v=1750188847",
}
BISCUIT = {   # sin «type»: el formato va en el título
    "id": 11824021274951, "title": "Biscuit - Biscuit - CD", "type": "",
    "price": "16.00", "available": True, "vendor": "UNDERGROUND",
    "handle": "biscuit-biscuit-cd", "url": "/products/biscuit-biscuit-cd?_pos=2&_psq=gorilla+biscuits",
}
QUICKSAND = {  # vinilo declarado
    "id": 11395440574791, "title": "Quicksand - Quicksand - 7\" - Color", "type": "Vinilo",
    "price": "28.00", "available": True, "handle": "quicksand-quicksand-7-color",
    "url": "/products/quicksand-quicksand-7-color",
}
GORILLAZ = {   # 2xLP con «type» vacío
    "id": 11816690614599, "title": "Gorillaz - Cracker Island - 2xLP", "type": "",
    "price": "47.00", "available": True, "handle": "gorillaz-cracker-island-2xlp",
    "url": "/products/gorillaz-cracker-island-2xlp",
}
NEVERMIND = {  # CD de segunda mano
    "id": 12345678901234, "title": "Nirvana - Nevermind - CD - CD Muy Buen Estado (VG+) / "
             "Portada Muy Buen Estado (VG+)", "type": "CD", "price": "9.99", "available": True,
    "vendor": "DISCOS AMSTERDAM", "handle": "nirvana-nevermind-cd-cd-muy-buen-estado-vg",
    "url": "/products/nirvana-nevermind-cd",
}


def respuesta(*productos):
    return {"resources": {"results": {"products": list(productos)}}}


class PruebasMusicaAutonoma(unittest.TestCase):
    def setUp(self):
        self.tienda = musica_autonoma.MusicaAutonoma()

    def con_productos(self, *productos):
        """_get responde con estos productos (en una o en dos llamadas)."""
        return mock.patch.object(self.tienda, "_get", return_value=respuesta(*productos))

    def test_separar_los_campos_del_titulo(self):
        s = musica_autonoma.separar
        self.assertEqual(s(GORILLA["title"]),
                         ("Gorilla Biscuits", "Gorilla Biscuits", "CD", False))
        self.assertEqual(s("Biscuit - Biscuit - CD"), ("Biscuit", "Biscuit", "CD", False))
        self.assertEqual(s("Gorillaz - Cracker Island - 2xLP"),
                         ("Gorillaz", "Cracker Island", "2xLP", False))
        # el estado va tras el formato: es de segunda mano
        self.assertEqual(s(NEVERMIND["title"])[3], True)
        self.assertEqual(s("Turnstile - Never Enough - CD - 2025"),
                         ("Turnstile", "Never Enough", "CD", False))
        # sin separador: no hay artista
        self.assertEqual(s("Solo Un Título"), ("", "Solo Un Título", None, False))

    def test_formato_cd(self):
        f = musica_autonoma._formato_cd
        self.assertEqual(f("CD"), "CD")
        self.assertEqual(f("2xCD"), "2xCD")
        self.assertEqual(f("cd"), "CD")
        self.assertIsNone(f("LP"))
        self.assertIsNone(f('7"'))
        self.assertIsNone(f("Vinilo"))

    def test_cd_del_catalogo(self):
        with self.con_productos(GORILLA):
            ofertas = self.tienda.buscar("Gorilla Biscuits", "Gorilla Biscuits")
        self.assertEqual(len(ofertas), 1)
        o = ofertas[0]
        self.assertEqual(o["tienda"], "Música Autónoma")
        self.assertEqual(o["producto_id"], "10212716478791")
        self.assertEqual(o["nombre"], "Gorilla Biscuits – Gorilla Biscuits")
        self.assertEqual(o["url"], musica_autonoma.WEB + "/products/" + GORILLA["handle"])
        self.assertEqual(o["precio"], 1699)
        self.assertTrue(o["en_stock"])
        self.assertEqual(o["formato"], "CD")
        self.assertIsNone(o["sello"])   # el vendor es la tienda que vende, no el sello
        self.assertEqual(o["imagen"], GORILLA["image"])

    def test_sin_type_el_formato_va_en_el_titulo(self):
        with self.con_productos(BISCUIT):
            ofertas = self.tienda.buscar("Biscuit", "Biscuit")
        self.assertEqual([o["formato"] for o in ofertas], ["CD"])
        self.assertEqual([o["nombre"] for o in ofertas], ["Biscuit – Biscuit"])

    def test_los_vinilos_no_cuentan(self):
        with self.con_productos(QUICKSAND, GORILLAZ):
            self.assertEqual(self.tienda.buscar("Quicksand", "Quicksand"), [])
            self.assertEqual(self.tienda.buscar("Gorillaz", "Cracker Island"), [])

    def test_2xcd(self):
        doble = dict(GORILLA, id=999, title="Descendents - Everything Sucks - 2xCD", price="19.99",
                     handle="descendents-everything-sucks-2xcd", url="/products/descendents-everything-sucks-2xcd")
        with self.con_productos(doble):
            ofertas = self.tienda.buscar("Descendents", "Everything Sucks")
        self.assertEqual([o["formato"] for o in ofertas], ["2xCD"])

    def test_sin_type_ni_formato_en_el_titulo_se_mira_el_enlace(self):
        raro = {"id": 555, "title": "Minor Threat - Complete Discography", "type": "",
                "price": "12.00", "available": False, "handle": "minor-threat-complete-discography-cd",
                "url": "/products/minor-threat-complete-discography-cd"}
        with self.con_productos(raro):
            ofertas = self.tienda.buscar("Minor Threat", "Complete Discography")
        self.assertEqual([o["formato"] for o in ofertas], ["CD"])
        self.assertEqual([o["en_stock"] for o in ofertas], [False])   # agotado también se enseña

    def test_sin_ningun_formato_no_cuenta(self):
        misterio = {"id": 556, "title": "Otro Grupo - Otro Disco", "type": "",
                    "price": "10.00", "handle": "otro-grupo-otro-disco", "url": "/products/x"}
        with self.con_productos(misterio):
            self.assertEqual(self.tienda.buscar("Otro Grupo", "Otro Disco"), [])

    def test_segunda_mano(self):
        with self.con_productos(NEVERMIND):
            ofertas = self.tienda.buscar("Nirvana", "Nevermind")
        self.assertEqual([o["formato"] for o in ofertas], ["CD (2ª mano)"])
        self.assertEqual([o["nombre"] for o in ofertas], ["Nirvana – Nevermind"])

    def test_busca_solo_con_el_titulo_si_llenan_los_resultados(self):
        llena = [dict(BISCUIT, id=i, title=f"Grupo {i} - Disco {i} - LP", handle=f"g{i}-lp",
                      url=f"/products/g{i}-lp") for i in range(10)]
        discos = {"Gorilla Biscuits Gorilla Biscuits": respuesta(*llena),
                  "Gorilla Biscuits": respuesta(GORILLA)}
        with mock.patch.object(self.tienda, "_get",
                               side_effect=lambda params: discos[params["q"]]):
            ofertas = self.tienda.buscar("Gorilla Biscuits", "Gorilla Biscuits")
        self.assertEqual(len(ofertas), 1)
        self.assertEqual(ofertas[0]["producto_id"], "10212716478791")

    def test_url_sin_parametros_de_seguimiento(self):
        with self.con_productos(BISCUIT):
            ofertas = self.tienda.buscar("Biscuit", "Biscuit")
        self.assertEqual(ofertas[0]["url"], musica_autonoma.WEB + "/products/biscuit-biscuit-cd")

    def test_coincide_rechaza_a_otro_artista(self):
        con_titulo = dict(GORILLA, id=888, title="Otros Biscuits – Gorilla Biscuits - CD")
        with self.con_productos(con_titulo):
            self.assertEqual(self.tienda.buscar("Gorilla Biscuits", "Gorilla Biscuits"), [])


if __name__ == "__main__":
    unittest.main()
