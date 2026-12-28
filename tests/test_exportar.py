"""Exportar (CSV): la lista de discos con su mejor precio y el historial completo
de precios, con el separador y la codificación pensados para Excel/LibreOffice."""

import csv
import io
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import db
import web


def filas_csv(cuerpo):
    # utf-8-sig quita el BOM para comparar las filas cómodamente (el BOM se comprueba aparte)
    texto = cuerpo.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(texto), delimiter=";"))


class PruebasExportar(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def oferta(self, disco, tienda="Tapiman", precio=1000, stock=True, producto="1",
               nombre="Low - Secret Name"):
        return db.guardar_oferta(self.con, disco, {"tienda": tienda, "producto_id": producto,
                                                   "nombre": nombre, "url": "u", "formato": "CD",
                                                   "sello": None, "precio": precio, "en_stock": stock})

    def test_lista_de_discos(self):
        a = db.anadir_disco(self.con, "Low", "Secret Name", anio=1999)
        self.oferta(a, "Tapiman", 1234, producto="1")
        self.oferta(a, "Bebsi", 999, producto="2")            # el mejor: el más barato con stock
        db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")   # sin buscar todavía
        apartado = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.apartar_sin_resultados(self.con, apartado)          # fuera de la exportación
        self.con.commit()
        filas = filas_csv(web.csv_discos(self.con))
        self.assertEqual(filas[0], ["id", "artista", "título", "año", "añadido", "objetivo (€)",
                                    "mejor precio (€)", "tienda del mejor precio", "ofertas",
                                    "última búsqueda", "estado"])
        self.assertEqual(len(filas), 3)   # cabecera + 2 discos (el apartado, fuera)
        self.assertEqual(filas[1][:4], [str(a), "Low", "Secret Name", "1999"])
        self.assertEqual(filas[1][5:9], ["", "9,99", "Bebsi", "2"])
        self.assertEqual(filas[2][9:11], ["", "todavía sin buscar"])

    def test_estados_de_cada_disco(self):
        con_objetivo = db.anadir_disco(self.con, "Low", "Secret Name", precio_objetivo=1500)
        self.oferta(con_objetivo, precio=1234)
        agotado = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        self.oferta(agotado, stock=False)
        incompleto = db.anadir_disco(self.con, "Nadie", "Nada")
        sinres = db.anadir_disco(self.con, "Low", "Songs for a Dead Pilot")
        self.con.execute("UPDATE discos SET ultima_busqueda='2026-01-02T03:04:05',"
                         " busqueda_incompleta='BCore Disc' WHERE id=?", (incompleto,))
        self.con.execute("UPDATE discos SET ultima_busqueda='2026-01-02T03:04:05' WHERE id IN (?,?)",
                         (agotado, sinres))
        self.con.commit()
        filas = {f[2]: f for f in filas_csv(web.csv_discos(self.con))[1:]}
        self.assertEqual(filas["Secret Name"][5], "15,00")
        self.assertEqual(filas["Secret Name"][10], "")
        self.assertEqual(filas["Things We Lost in the Fire"][10], "agotado")
        self.assertEqual(filas["Nada"][10], "búsqueda incompleta")
        self.assertEqual(filas["Songs for a Dead Pilot"][10], "sin resultados")

    def test_historial_de_precios(self):
        a = db.anadir_disco(self.con, "Low", "Secret Name")
        cur = self.con.execute(
            "INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, formato, sello, visto)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (a, "Tapiman", "1", "Low - Secret Name", "u", "CD", None, "2026-01-03T00:00:00"))
        oid = cur.lastrowid
        self.con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oid, "2026-01-01T00:00:00", 1000, 1))
        self.con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oid, "2026-01-03T00:00:00", 900, 1))
        b = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        self.oferta(b, tienda="Bebsi", precio=800, stock=False, producto="2", nombre="Sinsemilla")
        self.con.commit()
        filas = filas_csv(web.csv_historial(self.con))
        self.assertEqual(filas[0], ["disco", "artista", "título", "tienda", "edición", "fecha",
                                    "precio (€)", "en stock"])
        self.assertEqual([f[3] for f in filas[1:]], ["Bebsi", "Tapiman", "Tapiman"])
        self.assertEqual([f[4] for f in filas[1:]], ["Sinsemilla", "Low - Secret Name", "Low - Secret Name"])
        self.assertEqual([f[6] for f in filas[1:]], ["8,00", "10,00", "9,00"])
        self.assertEqual([f[7] for f in filas[1:]], ["no", "sí", "sí"])
        self.assertTrue(filas[2][5].startswith("2026-01-01 "))   # la «T» se cambia por un espacio

    def test_el_csv_lleva_bom_y_separador_de_punto_y_coma(self):
        texto = web.csv_discos(self.con).decode("utf-8")   # sin discos: solo la cabecera
        self.assertTrue(texto.startswith("\ufeff"))
        self.assertIn("id;artista;título", texto)
        self.assertTrue(texto.endswith("\r\n"))

    def test_pagina_de_exportar(self):
        h = web.pagina_exportar(self.con)
        self.assertIn("<a href='/exportar/discos.csv'>", h)
        self.assertIn("<a href='/exportar/historial.csv'>", h)
        self.assertIn("no es la copia de seguridad completa", h)
        self.assertIn("<title>CD Tracker · Exportar</title>", h)

    def test_boton_exportar_en_la_cabecera(self):
        self.assertIn("<form method='get' action='/exportar'>", web.pagina(self.con))


class PruebasDescarga(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        hilo = threading.Thread(target=self.srv.serve_forever, daemon=True)
        hilo.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), hilo.join()))

    def test_descarga_con_cabeceras_de_fichero(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.server_port}/exportar/discos.csv",
                                    timeout=5) as r:
            self.assertTrue(r.headers["Content-Type"].startswith("text/csv"))
            self.assertIn("attachment", r.headers["Content-Disposition"])
            self.assertRegex(r.headers["Content-Disposition"],
                             r'filename="cdtracker-discos-\d{4}-\d\d-\d\d\.csv"')
            self.assertTrue(r.read().decode("utf-8").startswith("\ufeff"))

    def test_la_pagina_de_exportar_se_sirve(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.server_port}/exportar", timeout=5) as r:
            cuerpo = r.read().decode("utf-8")
        self.assertIn("Historial de precios (CSV)", cuerpo)
        self.assertIn("<title>CD Tracker · Exportar</title>", cuerpo)


if __name__ == "__main__":
    unittest.main()
