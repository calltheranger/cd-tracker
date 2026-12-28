"""La línea de «qué ha cambiado» de la página principal: compara lo que se ve de
cada disco ahora con lo que había en la última visita (o al empezar el día), a
partir del historial de precios."""

import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import db
import web

AHORA = datetime.now()
CORTE = (AHORA - timedelta(hours=24)).isoformat(timespec="seconds")   # «última visita» de las pruebas
ANTES = (AHORA - timedelta(hours=48)).isoformat(timespec="seconds")   # antes de esa visita
DESPUES = (AHORA - timedelta(hours=1)).isoformat(timespec="seconds")  # después de esa visita
VIEJO = (AHORA - timedelta(hours=72)).isoformat(timespec="seconds")   # un disco seguido de antes
NUEVO = (AHORA - timedelta(hours=23)).isoformat(timespec="seconds")   # un disco añadido en el periodo


class PruebasCambios(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def disco(self, artista="Low", titulo="Secret Name", creado=VIEJO):
        i = db.anadir_disco(self.con, artista, titulo)
        self.con.execute("UPDATE discos SET creado=? WHERE id=?", (creado, i))
        self.con.commit()
        return i

    def oferta(self, disco, tienda="Tapiman", producto="1", nombre="Low - Secret Name"):
        cur = self.con.execute(
            "INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, formato, sello, visto)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (disco, tienda, producto, nombre, "u", "CD", None, "2026-01-01T00:00:00"))
        self.con.commit()
        return cur.lastrowid

    def precio(self, oid, fecha, precio, stock=True):
        self.con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oid, fecha, precio, int(stock)))

    def caja(self, visita=CORTE):
        return web.caja_cambios(self.con, visita)

    def test_bajada_de_precio(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 900)
        self.con.commit()
        caja = self.caja()
        self.assertIn("Cambios desde tu última visita (", caja)
        self.assertIn("1 disco más barato", caja)
        self.assertIn("de 10,00 € a 9,00 €", caja)
        self.assertIn("<a href='#d1'>Low – Secret Name</a>", caja)

    def test_subida_de_precio(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 900)
        self.precio(oid, DESPUES, 1000)
        self.con.commit()
        caja = self.caja()
        self.assertIn("1 disco más caro", caja)
        self.assertIn("de 9,00 € a 10,00 €", caja)
        self.assertNotIn("más barato", caja)

    def test_agotado(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 1000, stock=False)
        self.con.commit()
        caja = self.caja()
        self.assertIn("1 disco se ha agotado", caja)
        self.assertNotIn("más caro", caja)

    def test_vuelve_a_tener_stock(self):
        oid = self.oferta(self.disco(), tienda="Tremolo")
        self.precio(oid, ANTES, 1000, stock=False)
        self.precio(oid, DESPUES, 1000)
        self.con.commit()
        caja = self.caja()
        self.assertIn("1 disco vuelve a tener stock", caja)
        self.assertIn("vuelve a tener stock desde 10,00 € en <a class='tienda'", caja)

    def test_primera_busqueda_no_es_que_vuelva(self):
        # Un disco seguido de antes que no se había encontrado todavía: que ahora
        # salga con stock no es «vuelve a tener stock», sino una edición nueva.
        oid = self.oferta(self.disco())
        self.precio(oid, DESPUES, 1000)
        self.con.commit()
        caja = self.caja()
        self.assertNotIn("vuelve a tener stock", caja)
        self.assertNotIn("más barato", caja)
        self.assertIn("1 edición nueva", caja)

    def test_disco_anadido_en_el_periodo_no_cuenta(self):
        # Añadido después de la última visita: los resultados de su primera
        # búsqueda no son «cambios» (se saben recién añadidos).
        oid = self.oferta(self.disco(creado=NUEVO))
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 900)
        self.con.commit()
        self.assertEqual(self.caja(), "")

    def test_edicion_nueva(self):
        # Una edición más cara de lo que ya había: cuenta como «edición nueva», no como bajada.
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 500)
        nueva = self.oferta(self.disco(), tienda="Tremolo", producto="2")
        self.precio(nueva, DESPUES, 800)
        self.con.commit()
        caja = self.caja()
        self.assertIn("1 edición nueva", caja)
        self.assertIn("edición nueva en <a class='tienda'", caja)
        self.assertNotIn("más barato", caja)

    def test_edicion_nueva_agotada_no_cuenta(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 500)
        nueva = self.oferta(self.disco(), tienda="Tremolo", producto="2")
        self.precio(nueva, DESPUES, 800, stock=False)
        self.con.commit()
        self.assertEqual(self.caja(), "")

    def test_descartadas_y_apagadas_no_cuentan(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 900)
        otra = self.oferta(self.disco(), tienda="Bebsi", producto="2")
        self.precio(otra, ANTES, 500)
        self.precio(otra, DESPUES, 100)
        self.con.commit()
        db.descartar_oferta(self.con, otra)
        caja = self.caja()
        self.assertIn("1 disco más barato", caja)
        self.assertNotIn("Bebsi", caja)   # la descartada no se cuenta (ni como mejor precio)
        db.descartar_oferta(self.con, oid)
        self.assertEqual(self.caja(), "")
        db.recuperar_descartadas(self.con, 1)
        db.apagar_tiendas(self.con, ["Tapiman", "Bebsi"])
        self.assertEqual(self.caja(), "")

    def test_sin_cambios_no_pinta_nada(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 1000)
        self.con.commit()
        self.assertEqual(self.caja(), "")
        self.assertNotIn("class='cambios'", web.pagina(self.con))

    def test_linea_con_varios_cambios(self):
        oid = self.oferta(self.disco("Low", "Secret Name"))
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 900)
        oid2 = self.oferta(self.disco("Yo La Tengo", "Fakebook"), producto="2", nombre="YLT - Fakebook")
        self.precio(oid2, ANTES, 900, stock=False)
        self.precio(oid2, DESPUES, 800)
        self.con.commit()
        self.assertIn("1 disco más barato, 1 disco vuelve a tener stock", self.caja())

    def test_plural(self):
        for titulo in ("Secret Name", "Fakebook"):
            oid = self.oferta(self.disco("Low", titulo), producto=titulo[:3])
            self.precio(oid, ANTES, 1000)
            self.precio(oid, DESPUES, 900)
        self.con.commit()
        self.assertIn("2 discos más baratos", self.caja())

    def test_limite_de_la_lista(self):
        for n in range(13):
            oid = self.oferta(self.disco("Low", f"Disco {n}"), producto=str(n))
            self.precio(oid, ANTES, 1000)
            self.precio(oid, DESPUES, 900)
        self.con.commit()
        caja = self.caja()
        self.assertEqual(caja.count("<li>"), 13)   # 12 cambios + el «y 1 cambio más»
        self.assertIn("… y 1 cambio más.", caja)

    def test_la_linea_sale_sobre_la_lista(self):
        oid = self.oferta(self.disco())
        self.precio(oid, ANTES, 1000)
        self.precio(oid, DESPUES, 900)
        self.con.commit()
        pagina = web.pagina(self.con, visita=CORTE)
        self.assertIn("class='cambios'", pagina)
        self.assertLess(pagina.index("class='cambios'"), pagina.index("<section id='d1'"))
        self.assertLess(pagina.index("class='cambios'"), pagina.index("class='anadir'"))

    def test_corte_sin_cookie_es_el_principio_del_dia(self):
        oid = self.oferta(self.disco())
        self.precio(oid, (AHORA - timedelta(days=2)).isoformat(timespec="seconds"), 1000)
        self.precio(oid, AHORA.isoformat(timespec="seconds"), 900)
        self.con.commit()
        caja = web.caja_cambios(self.con)   # sin visita: se compara con lo que va de hoy
        self.assertIn("Cambios de hoy: 1 disco más barato", caja)

    def test_cuando_txt(self):
        self.assertRegex(web.cuando_txt(AHORA.isoformat(timespec="seconds")), r"^hoy a las \d\d:\d\d$")
        ayer = (AHORA - timedelta(days=1)).isoformat(timespec="seconds")
        self.assertRegex(web.cuando_txt(ayer), r"^ayer a las \d\d:\d\d$")
        hace3 = datetime.now() - timedelta(days=3)
        esperado = f"el {web.DIAS_SEMANA[hace3.weekday()]} a las {hace3.strftime('%H:%M')}"
        self.assertEqual(web.cuando_txt(hace3.isoformat(timespec="seconds")), esperado)
        hace100 = datetime.now() - timedelta(days=100)
        self.assertRegex(web.cuando_txt(hace100.isoformat(timespec="seconds")),
                         r"^el \d{1,2}/\d{1,2}(/\d{4})? a las \d\d:\d\d$")


class PruebasVisita(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        # Un disco seguido, con su precio de hace dos días: antes de la primera visita
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        cur = self.con.execute(
            "INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, formato, sello, visto)"
            " VALUES (?,?,?,?,?,?,?,?)", (i, "Tapiman", "1", "Low - Secret Name", "u", "CD", None, "2026-01-01"))
        self.con.execute("INSERT INTO precios VALUES (?,?,?,?)",
                         (cur.lastrowid, (AHORA - timedelta(days=2)).isoformat(timespec="seconds"), 1000, 1))
        self.con.commit()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        hilo = threading.Thread(target=self.srv.serve_forever, daemon=True)
        hilo.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), hilo.join()))
        time.sleep(1.1)   # que la visita quede claramente después del disco creado arriba

    def get(self, cookie=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}/")
        if cookie:
            req.add_header("Cookie", cookie)
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.headers.get("Set-Cookie", ""), r.read().decode("utf-8")

    def test_la_visita_se_recuerda_en_una_cookie(self):
        set_cookie, cuerpo = self.get()
        self.assertRegex(set_cookie, r"^visita=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d; Path=/;")
        self.assertNotIn("class='cambios'", cuerpo)

    def test_lo_cambiado_desde_la_visita_sale_en_la_linea(self):
        set_cookie, _ = self.get()
        db.guardar_oferta(self.con, 1, {"tienda": "Tapiman", "producto_id": "1", "nombre": "Low - Secret Name",
                                        "url": "u", "formato": "CD", "sello": None, "precio": 900, "en_stock": True})
        self.con.commit()   # el servidor mira la base con su propia conexión
        _, cuerpo = self.get(cookie=set_cookie.split(";")[0])
        self.assertIn("Cambios desde tu última visita", cuerpo)
        self.assertIn("1 disco más barato", cuerpo)
        self.assertIn("de 10,00 € a 9,00 €", cuerpo)


if __name__ == "__main__":
    unittest.main()
