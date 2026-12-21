import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import musicbrainz
import portadas


class PruebasDisco(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def fila(self, artista, titulo):
        return self.con.execute("SELECT * FROM discos WHERE artista=? AND titulo=?", (artista, titulo)).fetchone()

    def test_el_id_de_un_disco_borrado_no_se_reutiliza(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        viejo = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.borrar_disco(self.con, viejo)   # era el último: antes su id se volvía a dar
        nuevo = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        self.assertGreater(nuevo, viejo)

    def test_una_portada_suelta_no_se_pega_al_disco_nuevo(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        db.ruta_portada(2).parent.mkdir(exist_ok=True)
        db.ruta_portada(2).write_bytes(b"portada de otro disco")
        nuevo = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        self.assertEqual(nuevo, 2)
        self.assertFalse(db.ruta_portada(nuevo).exists())

    def test_anadir_devuelve_id(self):
        a = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        b = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        self.assertIsInstance(a, int)
        self.assertEqual(a, b)
        self.assertEqual(self.con.execute("SELECT count(*) FROM discos").fetchone()[0], 1)

    def test_anadir_guarda_mbid_y_anio(self):
        db.anadir_disco(self.con, "Low", "Things We Lost in the Fire", mbid="abc", anio=2001)
        d = self.fila("Low", "Things We Lost in the Fire")
        self.assertEqual((d["mbid"], d["anio"]), ("abc", 2001))

    def test_anadir_no_pisa_mbid(self):
        db.anadir_disco(self.con, "A", "Uno", mbid="abc", anio=2001)
        db.anadir_disco(self.con, "A", "Uno", mbid="xyz", anio=1999)
        d = self.fila("A", "Uno")
        self.assertEqual((d["mbid"], d["anio"]), ("abc", 2001))
        db.anadir_disco(self.con, "B", "Dos")
        db.anadir_disco(self.con, "B", "Dos", mbid="xyz", anio=1999)
        d = self.fila("B", "Dos")
        self.assertEqual((d["mbid"], d["anio"]), ("xyz", 1999))


class PruebasPortada(unittest.TestCase):
    def test_portada_usa_mbid(self):
        pedidas = []

        def abrir(url):
            pedidas.append(url)
            return "image/jpeg", b"datos"

        def no_debe_llamarse(*args, **kwargs):
            self.fail("no debe buscar en MusicBrainz si ya hay mbid")

        with mock.patch.object(portadas, "_abrir", abrir), \
                mock.patch.object(musicbrainz, "pedir", no_debe_llamarse):
            datos, fuente = portadas.buscar("X", "Y", mbid="abc")
        self.assertEqual(pedidas, [musicbrainz.URL_PORTADA.format("abc")])
        self.assertEqual(datos, b"datos")


if __name__ == "__main__":
    unittest.main()
