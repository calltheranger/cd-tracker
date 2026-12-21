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

    def test_primer_intento_sin_portada_no_cuenta_como_intento(self):
        i = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        disco = self.con.execute("SELECT * FROM discos WHERE id=?", (i,)).fetchone()
        with mock.patch.object(portadas, "buscar", return_value=(None, None)):
            portadas.actualizar_portada(self.con, disco, previa=True)
        fila = self.con.execute("SELECT portada_intento FROM discos WHERE id=?", (i,)).fetchone()
        self.assertIsNone(fila["portada_intento"])   # luego se prueba con las imágenes de las tiendas


if __name__ == "__main__":
    unittest.main()
