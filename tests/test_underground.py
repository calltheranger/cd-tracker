"""Underground: limpieza del HTML de los nombres (artista en negrita, título tras
el salto, formato entre paréntesis), filtro por el atributo «Formato» y búsqueda
por el buscador de WooCommerce. Todo sin red, con productos reales capturados de
la web."""
import unittest
from unittest import mock

from tiendas import underground

ANTHRAX = {  # CD normal, con el formato en el paréntesis
    "id": 47391, "name": "<strong>Anthrax</strong> <br>State of Euphoria</br> (CD)",
    "permalink": "https://undergroundrecordshop.es/producto/anthrax-state-of-euphoria-cd/",
    "prices": {"price": "1000", "regular_price": "1000", "sale_price": "1000",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2026/12/Anthrax.jpg",
                "thumbnail": "https://undergroundrecordshop.es/wp-content/uploads/2026/12/Anthrax-600x600.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "CD"}]}],
    "categories": [{"id": 189, "name": "Metal"}],
}
KEITH_2CD = {  # doble CD: el paréntesis lo dice
    "id": 47288, "name": "<strong>Keith Richards</strong> <br>Talk is Cheap</br> (2CD)",
    "permalink": "https://undergroundrecordshop.es/producto/keith-richards-talk-is-cheap-2cd/",
    "prices": {"price": "1200", "regular_price": "1200", "sale_price": "1200",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2026/12/Keith-Richards.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "CD"}]}],
    "categories": [{"id": 112, "name": "Classic Rock"}],
}
KEITH_LP = {  # el mismo disco en vinilo: no vale
    "id": 43763, "name": "<strong>Keith Richards</strong> <br>Talk is Cheap</br> (LP)",
    "permalink": "https://undergroundrecordshop.es/producto/keith-richards-talk-is-cheap/",
    "prices": {"price": "2950", "regular_price": "2950", "sale_price": "2950",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2026/07/Keith-Richards.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "Vinilo"}]}],
    "categories": [{"id": 112, "name": "Classic Rock"}],
}
BIFFY = {  # solo vinilo
    "id": 47393, "name": "<strong>Biffy Clyro</strong> <br>Futique</br> (LP)",
    "permalink": "https://undergroundrecordshop.es/producto/biffy-clyro-futique-lp/",
    "prices": {"price": "2000", "regular_price": "2000", "sale_price": "2000",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2026/12/Biffy-Clyro.png"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "Vinilo"}]}],
    "categories": [{"id": 94, "name": "Rock Alternativo"}],
}
PETTY = {  # pack con más cosas: CD entre varios formatos, entidades HTML en el nombre
    "id": 47306, "name": "<strong>Tom Petty &#038; The Heartbreakers</strong> "
                         "<br>Origins 1971-1978</br> (4CD/DVD/Bluray/Libro)",
    "permalink": "https://undergroundrecordshop.es/producto/tom-petty-origins-1971-1978/",
    "prices": {"price": "11000", "regular_price": "11000", "sale_price": "11000",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [],
    "attributes": [{"taxonomy": "pa_formato",
                    "terms": [{"name": "BluRay"}, {"name": "CD"}, {"name": "DVD"}]}],
    "categories": [{"id": 74, "name": "Rock"}],
}
MURDER = {  # CD-EP, agotado
    "id": 47344, "name": "<strong>The Murder City Devils</strong> <br>Thelema</br> (CD-EP)",
    "permalink": "https://undergroundrecordshop.es/producto/the-murder-city-devils-thelema-cd-ep/",
    "prices": {"price": "1000", "regular_price": "1000", "sale_price": "1000",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": False,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2026/12/Thelema.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "CD"}]}],
    "categories": [],
}
DIRE_STRAITS = {  # disco homónimo: el título es solo el formato '(CD)'
    "id": 47061, "name": "<strong>Dire Straits</strong> <br>(CD)</br>",
    "permalink": "https://undergroundrecordshop.es/producto/dire-straits-cd/",
    "prices": {"price": "900", "regular_price": "900", "sale_price": "900",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2025/01/Dire-Straits.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "CD"}]}],
    "categories": [],
}
LINKIN_PARK = {  # sin formato en el nombre: se toma del atributo
    "id": 45418, "name": "<strong>Linkin Park</strong> <br>Reanimation</br>",
    "permalink": "https://undergroundrecordshop.es/producto/linkin-park-reanimation/",
    "prices": {"price": "1300", "regular_price": "1300", "sale_price": "1300",
               "currency_code": "EUR", "currency_minor_unit": 2},
    "is_in_stock": True,
    "images": [{"src": "https://undergroundrecordshop.es/wp-content/uploads/2025/06/Reanimation.jpg"}],
    "attributes": [{"taxonomy": "pa_formato", "terms": [{"name": "CD"}]}],
    "categories": [],
}


def respuesta(*productos):
    return list(productos)


class PruebasUnderground(unittest.TestCase):
    def setUp(self):
        self.tienda = underground.Underground()

    def con_productos(self, *productos):
        """_get responde con estos productos (en una o en dos llamadas)."""
        return mock.patch.object(self.tienda, "_get",
                                 side_effect=lambda params: respuesta(*productos))

    def test_limpiar_los_nombres(self):
        l = underground.limpiar
        self.assertEqual(l(ANTHRAX["name"]), "Anthrax – State of Euphoria (CD)")
        self.assertEqual(l(PETTY["name"]),
                         "Tom Petty & The Heartbreakers – Origins 1971-1978 (4CD/DVD/Bluray/Libro)")
        # sin formato en el nombre: solo artista – título
        self.assertEqual(l(LINKIN_PARK["name"]), "Linkin Park – Reanimation")
        # el homónimo solo dice el formato: se queda como título
        self.assertEqual(l(DIRE_STRAITS["name"]), "Dire Straits – (CD)")

    def test_separar(self):
        s = underground.separar
        self.assertEqual(s("Anthrax – State of Euphoria (CD)"),
                         ("Anthrax", "State of Euphoria (CD)"))
        # el título puede llevar su propio « – » ('Heroes – Live in Europe 2016'):
        # el artista es solo lo primero
        self.assertEqual(s("King Crimson – Heroes – Live in Europe 2016 (CD)"),
                         ("King Crimson", "Heroes – Live in Europe 2016 (CD)"))
        self.assertEqual(s("Solo Un Título"), ("", "Solo Un Título"))

    def test_separar_los_homónimos(self):
        # 'Dire Straits – (CD)': el título es solo el formato; también se lee
        # como disco homónimo ('Dire Straits' de Dire Straits)
        self.assertEqual(underground.separar("Dire Straits – (CD)"),
                         [("Dire Straits", "(CD)"), ("Dire Straits", "Dire Straits")])
        # en un disco normal el paréntesis no borra el título
        self.assertEqual(underground.separar("Pretenders – Pretenders (CD)"),
                         ("Pretenders", "Pretenders (CD)"))

    def test_formato(self):
        f = underground.formato
        self.assertEqual(f(ANTHRAX, "Anthrax – State of Euphoria (CD)"), "CD")
        self.assertEqual(f(KEITH_2CD, "Keith Richards – Talk is Cheap (2CD)"), "2CD")
        self.assertEqual(f(PETTY, "Tom Petty & The Heartbreakers – Origins 1971-1978 "
                                  "(4CD/DVD/Bluray/Libro)"), "4CD/DVD/Bluray/Libro")
        self.assertEqual(f(MURDER, "The Murder City Devils – Thelema (CD-EP)"), "CD-EP")
        # el homónimo: el paréntesis es el título, pero también dice el formato
        self.assertEqual(f(DIRE_STRAITS, "Dire Straits – (CD)"), "CD")
        # sin paréntesis: el atributo «Formato»
        self.assertEqual(f(LINKIN_PARK, "Linkin Park – Reanimation"), "CD")
        self.assertIsNone(f({"attributes": []}, "Algo Sin Formato"))

    def test_cd_del_catalogo(self):
        with self.con_productos(ANTHRAX):
            ofertas = self.tienda.buscar("Anthrax", "State of Euphoria")
        self.assertEqual(len(ofertas), 1)
        o = ofertas[0]
        self.assertEqual(o["tienda"], "Underground")
        self.assertEqual(o["producto_id"], "47391")
        self.assertEqual(o["nombre"], "Anthrax – State of Euphoria (CD)")
        self.assertEqual(o["url"], ANTHRAX["permalink"])
        self.assertEqual(o["precio"], 1000)
        self.assertTrue(o["en_stock"])
        self.assertEqual(o["formato"], "CD")
        self.assertIsNone(o["sello"])  # no publica el sello
        self.assertEqual(o["imagen"], ANTHRAX["images"][0]["thumbnail"])

    def test_de_un_mismo_disco_solo_valen_los_cds(self):
        with self.con_productos(KEITH_2CD, KEITH_LP):
            ofertas = self.tienda.buscar("Keith Richards", "Talk is Cheap")
        self.assertEqual([o["producto_id"] for o in ofertas], ["47288"])
        self.assertEqual([o["formato"] for o in ofertas], ["2CD"])

    def test_los_discos_homónimos_se_encuentran(self):
        # la ficha solo dice el formato: se encuentra buscando el disco por su
        # nombre, que es el del grupo
        with self.con_productos(DIRE_STRAITS):
            ofertas = self.tienda.buscar("Dire Straits", "Dire Straits")
        self.assertEqual([o["nombre"] for o in ofertas], ["Dire Straits – (CD)"])
        self.assertEqual([o["formato"] for o in ofertas], ["CD"])

    def test_los_vinilos_no_cuentan(self):
        with self.con_productos(BIFFY):
            self.assertEqual(self.tienda.buscar("Biffy Clyro", "Futique"), [])

    def test_pack_con_varios_formatos(self):
        with self.con_productos(PETTY):
            ofertas = self.tienda.buscar("Tom Petty", "Origins 1971-1978")
        self.assertEqual([o["formato"] for o in ofertas], ["4CD/DVD/Bluray/Libro"])
        self.assertEqual([o["nombre"] for o in ofertas],
                         ["Tom Petty & The Heartbreakers – Origins 1971-1978 (4CD/DVD/Bluray/Libro)"])

    def test_agotado_tambien_se_ensena(self):
        with self.con_productos(MURDER):
            ofertas = self.tienda.buscar("The Murder City Devils", "Thelema")
        self.assertEqual([o["formato"] for o in ofertas], ["CD-EP"])
        self.assertEqual([o["en_stock"] for o in ofertas], [False])

    def test_sin_formato_en_el_nombre_se_mira_el_atributo(self):
        with self.con_productos(LINKIN_PARK):
            ofertas = self.tienda.buscar("Linkin Park", "Reanimation")
        self.assertEqual([o["nombre"] for o in ofertas], ["Linkin Park – Reanimation"])
        self.assertEqual([o["formato"] for o in ofertas], ["CD"])

    def test_sin_atributo_de_formato_no_cuenta(self):
        misterio = {"id": 1, "name": "Alguien – Algo", "permalink": "https://x/p/",
                    "prices": ANTHRAX["prices"], "is_in_stock": True, "images": [],
                    "attributes": [], "categories": []}
        with self.con_productos(misterio):
            self.assertEqual(self.tienda.buscar("Alguien", "Algo"), [])

    def test_busca_por_el_artista_si_el_titulo_no_sale(self):
        # 'Northern Lights Southern Cross' no encuentra el disco (el nombre lleva
        # guión: 'Northern Lights – Southern Cross'); con el artista sí
        discos = {"State of Euphoria": respuesta(),
                  "Anthrax": respuesta(ANTHRAX)}
        with mock.patch.object(self.tienda, "_get",
                               side_effect=lambda params: discos[params["search"]]):
            ofertas = self.tienda.buscar("Anthrax", "State of Euphoria")
        self.assertEqual(len(ofertas), 1)
        self.assertEqual(ofertas[0]["producto_id"], "47391")

    def test_buscar_api_no_pide_categoria(self):
        # Las categorías de la tienda son géneros musicales: sin «category»
        # (pasar category=0 hace que la API no devuelva nada)
        capturada = []
        with mock.patch.object(self.tienda, "_get",
                               side_effect=lambda params: capturada.append(params) or []):
            self.tienda.buscar("Anthrax", "State of Euphoria")
        self.assertTrue(capturada)
        self.assertEqual([p["search"] for p in capturada],
                         ["State of Euphoria", "Anthrax"])  # título primero, artista después
        for params in capturada:
            self.assertNotIn("category", params)

    def test_coincide_rechaza_a_otro_artista(self):
        con_otro = dict(ANTHRAX, id=99, name="<strong>Ministry</strong> <br>State of Euphoria</br> (CD)")
        with self.con_productos(con_otro):
            self.assertEqual(self.tienda.buscar("Anthrax", "State of Euphoria"), [])


if __name__ == "__main__":
    unittest.main()
