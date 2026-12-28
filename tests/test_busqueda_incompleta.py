"""Discos cuya búsqueda no se puede terminar por fallos de tiendas: no se apartan
como «sin resultado» y la web lo explica en lugar de decir «no encontrado»."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cdtracker
import db
import portadas
import web


class Tienda:
    """Una tienda que responde bien; encuentra lo que se le da en ofertas."""

    def __init__(self, nombre, ofertas=()):
        self.NOMBRE = nombre
        self.ofertas = list(ofertas)

    def buscar(self, artista, titulo):
        return [dict(o, tienda=self.NOMBRE) for o in self.ofertas]


class TiendaRota:
    """Una tienda que falla siempre (p. ej. su web devuelve basura que no es JSON)."""

    def __init__(self, nombre):
        self.NOMBRE = nombre

    def buscar(self, artista, titulo):
        raise RuntimeError("pum")


OFERTA = {"producto_id": "b1", "nombre": "Sinsemilla", "url": "http://buena.es/x",
          "precio": 1000, "en_stock": True, "formato": "CD", "sello": None}


class PruebasBusquedaIncompleta(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def ejecutar(self, tiendas):
        # Con TIENDAS parcheada, actualizar busca en todas (búsqueda completa),
        # que es el único caso en el que se aparta un disco.
        for t in tiendas:
            cdtracker._candados.setdefault(id(t), threading.Lock())
        with mock.patch.object(cdtracker, "TIENDAS", tiendas), \
                mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            return cdtracker.actualizar(self.con, log=lambda *_: None)

    def disco(self, disco_id):
        return self.con.execute("SELECT * FROM discos WHERE id=?", (disco_id,)).fetchone()

    def test_una_tienda_que_falla_no_aparta_el_disco_y_deja_la_nota(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        errores = self.ejecutar([Tienda("Buena"), TiendaRota("Rota")])
        self.assertEqual(len(errores), 1)
        fila = self.disco(i)
        self.assertIsNone(fila["sin_resultados"])   # la búsqueda no se terminó: no se aparta
        self.assertEqual(fila["busqueda_incompleta"], "falló Rota")
        self.assertIsNotNone(fila["ultima_busqueda"])

    def test_busqueda_completa_sin_fallos_aparta_y_sin_nota(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        errores = self.ejecutar([Tienda("A"), Tienda("B")])
        self.assertEqual(errores, [])
        fila = self.disco(i)
        self.assertIsNotNone(fila["sin_resultados"])
        self.assertIsNone(fila["busqueda_incompleta"])

    def test_busqueda_completa_quita_la_nota_de_un_fallo_anterior(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.marcar_busqueda_incompleta(self.con, i, ["Rota"])
        self.ejecutar([Tienda("A"), Tienda("B")])
        fila = self.disco(i)
        self.assertIsNone(fila["busqueda_incompleta"])
        self.assertIsNotNone(fila["sin_resultados"])

    def test_el_fallo_de_una_tienda_no_tira_los_resultados_de_las_demas(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        errores = self.ejecutar([Tienda("Buena", [OFERTA]), TiendaRota("Rota")])
        self.assertEqual(len(errores), 1)
        ofertas = self.con.execute("SELECT tienda FROM ofertas WHERE disco_id=?", (i,)).fetchall()
        self.assertEqual([o["tienda"] for o in ofertas], ["Buena"])
        fila = self.disco(i)
        self.assertEqual(fila["busqueda_incompleta"], "falló Rota")
        self.assertIsNone(fila["sin_resultados"])

    def test_la_nota_nombra_las_tiendas_que_han_fallado(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        self.ejecutar([TiendaRota("B"), Tienda("A"), TiendaRota("C")])
        self.assertEqual(self.disco(i)["busqueda_incompleta"], "fallaron B y C")

    def test_con_muchas_tiendas_la_nota_resume(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.marcar_busqueda_incompleta(self.con, i, ["Uno"])
        self.assertEqual(self.disco(i)["busqueda_incompleta"], "falló Uno")
        db.marcar_busqueda_incompleta(self.con, i, ["Uno", "Dos"])
        self.assertEqual(self.disco(i)["busqueda_incompleta"], "fallaron Uno y Dos")
        db.marcar_busqueda_incompleta(self.con, i, ["Uno", "Dos", "Tres"])
        self.assertEqual(self.disco(i)["busqueda_incompleta"], "fallaron Uno, Dos y Tres")
        db.marcar_busqueda_incompleta(self.con, i, ["Uno", "Dos", "Tres", "Cuatro", "Cinco"])
        self.assertEqual(self.disco(i)["busqueda_incompleta"], "fallaron Uno, Dos, Tres y otros 2")

    def test_la_web_explica_que_la_busqueda_no_se_completo(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.marcar_busqueda_incompleta(self.con, i, ["BCore Disc"])
        self.con.execute("UPDATE discos SET ultima_busqueda=? WHERE id=?", (db.ahora(), i))
        self.con.commit()
        pagina = web.pagina(self.con)
        self.assertIn("La búsqueda no se ha completado (falló BCore Disc): se volverá a buscar.", pagina)
        self.assertNotIn("No se ha encontrado en CD en ninguna tienda.", pagina)


if __name__ == "__main__":
    unittest.main()
