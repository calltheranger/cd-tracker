import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cdtracker
import db
import portadas


class PruebasPortadaPrimero(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def test_la_portada_se_busca_mientras_las_tiendas_siguen_buscando(self):
        db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        portada_hecha = threading.Event()

        class Tienda:
            NOMBRE = "Lenta"

            def buscar(self, artista, titulo):
                # Si la portada se buscara después de las tiendas, esto no se cumpliría nunca
                if not portada_hecha.wait(5):
                    raise RuntimeError("la portada no se ha buscado mientras la tienda trabajaba")
                return []

        tienda = Tienda()
        cdtracker._candados.setdefault(id(tienda), threading.Lock())

        def portada(con, disco, imagenes_tienda=(), forzar=False, previa=False):
            if previa:
                portada_hecha.set()

        with mock.patch.object(cdtracker, "TIENDAS", [tienda]), \
                mock.patch.object(portadas, "actualizar_portada", side_effect=portada) as ap, \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            errores = cdtracker.actualizar(self.con, log=lambda *_: None)
        self.assertEqual(errores, [])
        self.assertTrue(ap.call_args_list[0].kwargs.get("previa"))

    def test_un_fallo_al_guardar_no_para_la_actualizacion_entera(self):
        import sqlite3
        uno, dos = db.anadir_disco(self.con, "Low", "Secret Name"), db.anadir_disco(self.con, "Pond", "Pond")

        class Tienda:
            NOMBRE = "A"

            def buscar(self, artista, titulo):
                return [{"tienda": "A", "producto_id": titulo, "nombre": titulo, "url": "u", "precio": 1000, "en_stock": True}]
        tienda, guardar = Tienda(), db.guardar_oferta
        cdtracker._candados.setdefault(id(tienda), threading.Lock())

        def falla_el_primero(con, disco_id, o):
            if disco_id == uno:
                raise sqlite3.OperationalError("database is locked")
            return guardar(con, disco_id, o)
        with mock.patch.object(cdtracker, "TIENDAS", [tienda]), \
                mock.patch.object(db, "guardar_oferta", side_effect=falla_el_primero), \
                mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            errores = cdtracker.actualizar(self.con, log=lambda *_: None)
        self.assertEqual([r[0] for r in self.con.execute("SELECT disco_id FROM ofertas")], [dos])
        self.assertEqual(len(errores), 1)
        self.assertIn("no se han podido guardar sus resultados", errores[0])
        fila = self.con.execute("SELECT sin_resultados, busqueda_incompleta FROM discos WHERE id=?", (uno,)).fetchone()
        self.assertIsNone(fila["sin_resultados"])       # no se da por no encontrado
        self.assertIsNotNone(fila["busqueda_incompleta"])

    def test_con_un_disco_la_barra_avanza_tienda_a_tienda(self):
        db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")

        class Tienda:
            def __init__(self, nombre):
                self.NOMBRE = nombre

            def buscar(self, artista, titulo):
                return []

        tiendas = [Tienda("A"), Tienda("B"), Tienda("C")]
        for t in tiendas:
            cdtracker._candados.setdefault(id(t), threading.Lock())
        avances = []
        with mock.patch.object(cdtracker, "TIENDAS", tiendas), \
                mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            cdtracker.actualizar(self.con, log=lambda *_: None, progreso=lambda *a: avances.append(a))
        por_tienda = [a for a in avances if len(a) == 4]
        self.assertEqual([(a[0], a[1], a[3]) for a in por_tienda], [(0, 3, "A"), (1, 3, "B"), (2, 3, "C")])
        self.assertEqual(por_tienda[0][2], "Black Uhuru – Sinsemilla")
        self.assertEqual(avances[-1], (1, 1, None))   # y al acabar se limpia

    def test_primer_intento_sin_portada_no_cuenta_como_intento(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        disco = self.con.execute("SELECT * FROM discos WHERE id=?", (i,)).fetchone()
        with mock.patch.object(portadas, "buscar", return_value=(None, None)):
            portadas.actualizar_portada(self.con, disco, previa=True)
        fila = self.con.execute("SELECT portada_intento FROM discos WHERE id=?", (i,)).fetchone()
        self.assertIsNone(fila["portada_intento"])   # luego se prueba con las imágenes de las tiendas


if __name__ == "__main__":
    unittest.main()
