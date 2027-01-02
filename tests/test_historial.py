"""Página de un disco (/disco/N): mejor precio a lo largo del tiempo y precio más bajo."""

import http.client
import re
import tempfile
import threading
import unittest
from pathlib import Path

import db
import web


class PruebasHistorial(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.disco = db.anadir_disco(self.con, "Low", "Secret <Name>")

    def precio(self, fecha, tienda, precio, stock=True):
        """Lo que se guardó de una tienda en una fecha (una oferta por tienda)."""
        oferta = self.con.execute("SELECT id FROM ofertas WHERE disco_id=? AND tienda=?", (self.disco, tienda)).fetchone()
        if not oferta:
            self.con.execute("INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, formato, visto) "
                             "VALUES (?,?,'1','x','https://tienda.example/1','CD',?)", (self.disco, tienda, fecha))
            oferta = self.con.execute("SELECT id FROM ofertas WHERE disco_id=? AND tienda=?", (self.disco, tienda)).fetchone()
        self.con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oferta["id"], fecha, precio, int(stock)))
        self.con.commit()
        return oferta["id"]

    def resumen(self):
        puntos, minimo, self.actual = web.historial_mejor_precio(self.con, self.disco)
        return [(f[:10], o and (o["precio"], o["tienda"])) for f, o in puntos], minimo

    def test_una_busqueda_cuenta_una_vez_aunque_las_tiendas_respondan_una_a_una(self):
        self.precio("2026-12-01T10:00:00", "Disco 100", 2000)
        self.precio("2026-12-01T10:01:00", "Tremolo", 1500)
        self.precio("2026-12-02T00:05:00", "Tremolo", 1400)
        self.assertEqual(self.resumen()[0], [("2026-12-01", (1500, "Tremolo")), ("2026-12-02", (1400, "Tremolo"))])

    def test_el_mismo_precio_en_otra_tienda_no_es_un_cambio(self):
        self.precio("2026-12-01T10:00:00", "Disco 100", 1500)
        self.precio("2026-12-04T10:00:00", "Tremolo", 1500)
        self.precio("2026-12-06T10:00:00", "Disco 100", 1500, stock=False)
        self.assertEqual(self.resumen()[0], [("2026-12-01", (1500, "Disco 100"))])   # quién lo tuvo primero
        self.assertEqual(self.actual["tienda"], "Tremolo")                           # y quién lo tiene ahora

    def test_el_minimo_es_de_cuando_habia_stock(self):
        self.precio("2026-12-01T10:00:00", "Disco 100", 2000)
        self.precio("2026-12-03T10:00:00", "Tremolo", 1200)
        self.precio("2026-12-05T10:00:00", "Tremolo", 1200, stock=False)
        self.precio("2026-12-06T10:00:00", "Tremolo", 900, stock=False)   # más barato, pero no se podía comprar
        puntos, minimo = self.resumen()
        self.assertEqual(puntos, [("2026-12-01", (2000, "Disco 100")), ("2026-12-03", (1200, "Tremolo")),
                                  ("2026-12-05", (2000, "Disco 100"))])
        self.assertEqual((minimo["precio"], minimo["tienda"], minimo["fecha"][:10]), (1200, "Tremolo", "2026-12-03"))

    def test_agotado_en_todas_es_un_hueco_en_la_linea(self):
        self.precio("2026-12-01T10:00:00", "Tremolo", 1500)
        self.precio("2026-12-05T10:00:00", "Tremolo", 1500, stock=False)
        self.precio("2026-12-09T10:00:00", "Tremolo", 1600)
        self.assertEqual([p for _, p in self.resumen()[0]], [(1500, "Tremolo"), None, (1600, "Tremolo")])
        html = web.pagina_disco(self.con, self.disco)
        self.assertEqual(re.search(r"<path d='([^']*)'", html[html.index("<figure"):])[1].count("M"), 2)   # dos tramos sueltos
        self.assertIn("En gris, cuando estaba agotado", html)
        self.assertIn("Agotado en todas", html)

    def test_no_cuentan_las_descartadas_ni_las_tiendas_apagadas(self):
        self.precio("2026-12-01T10:00:00", "Disco 100", 2000)
        db.descartar_oferta(self.con, self.precio("2026-12-02T10:00:00", "Tremolo", 500))
        self.precio("2026-12-03T10:00:00", "Marcapasos", 600)
        db.apagar_tiendas(self.con, ["Marcapasos"])
        puntos, minimo = self.resumen()
        self.assertEqual((puntos, minimo["precio"]), ([("2026-12-01", (2000, "Disco 100"))], 2000))

    def test_la_pagina_dice_el_minimo_y_cuanto_mas_cuesta_ahora(self):
        self.precio("2026-12-01T10:00:00", "Tremolo", 1450)
        self.precio("2026-12-05T10:00:00", "Tremolo", 1790)
        html = web.pagina_disco(self.con, self.disco)
        self.assertIn("Secret &lt;Name&gt;", html)
        self.assertNotIn("Secret <Name>", html)
        self.assertIn("Más bajo hasta ahora</div><div class='p'>14,50", html)
        self.assertIn("Tremolo · 1 dic 2026", html)
        self.assertIn("Ahora cuesta 3,40 € más que en su mejor momento", html)
        self.assertIn(f"<a href='/#d{self.disco}'>← Volver a mi lista</a>", html)
        self.precio("2026-12-08T10:00:00", "Tremolo", 1300)
        self.assertIn("Está en su precio más bajo.", web.pagina_disco(self.con, self.disco))

    def test_con_un_solo_precio_y_sin_ninguno(self):
        self.assertIn("Todavía no hay precios guardados", web.pagina_disco(self.con, self.disco))
        self.precio("2026-12-01T10:00:00", "Tremolo", 1450)
        html = web.pagina_disco(self.con, self.disco)
        self.assertIn("No ha cambiado desde que se encontró, el 1 dic 2026", html)
        self.assertNotIn("<div class='cambios-precio'>", html)
        self.assertNotIn("<figure", html)   # recién añadido: una raya plana no dice nada
        self.con.execute("UPDATE discos SET ultima_busqueda='2026-12-04T00:00:00'")
        self.assertIn("<figure", web.pagina_disco(self.con, self.disco))

    def test_las_marcas_del_eje_son_redondas_y_abarcan_los_precios(self):
        for bajo, alto in ((1450, 1450), (1500, 1500), (0, 30), (895, 2399), (1000, 250000)):
            marcas = web._marcas_eje(bajo, alto)
            self.assertTrue(marcas[0] <= bajo and alto <= marcas[-1] and 2 <= len(marcas) <= 5, (bajo, alto, marcas))

    def test_el_titulo_de_la_lista_lleva_a_la_pagina(self):
        self.assertIn(f"<a class='historial' href='/disco/{self.disco}' ", web.pagina(self.con))
        servidor = web.Servidor(("127.0.0.1", 0), web.Handler)
        self.addCleanup(servidor.server_close)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.shutdown)
        for ruta, estado in ((f"/disco/{self.disco}", 200), ("/disco/999", 404)):
            c = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=5)
            c.request("GET", ruta)
            self.assertEqual(c.getresponse().status, estado, ruta)
            c.close()


if __name__ == "__main__":
    unittest.main()
