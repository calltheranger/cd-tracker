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


class PruebasTiendasEliminadas(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def test_lo_guardado_de_hcpunk_com_se_borra_al_conectar(self):
        # El vendedor de Discogs «hcpunk.com» salió del programa: la misma tienda se
        # busca ahora como Música Autónoma, con su web propia. Lo que quede guardado
        # con su nombre, o con su nombre antiguo «ABODS HCPUNK.COM», se borra al
        # volver a conectar; lo de las demás tiendas se queda.
        self.con.execute(
            "INSERT INTO discos(id, artista, titulo, creado) VALUES (1, 'Low', 'Secret Name', '2026-01-01')")
        self.con.executemany(
            "INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, visto) VALUES (?,?,?,?,?,?)",
            [(1, "hcpunk.com", "p1", "Low - Secret Name", "https://www.discogs.com/sell/1", "2026-01-02"),
             (1, "ABODS HCPUNK.COM", "p2", "Low - Secret Name", "https://www.discogs.com/sell/2", "2026-01-02"),
             (1, "Música Autónoma", "p3", "Low - Secret Name", "https://hcpunk.com/products/low-secret-name", "2026-01-02")])
        self.con.executemany("INSERT INTO tiendas_buscadas VALUES (?,?)",
                             [("hcpunk.com", "2026-01-02"), ("Música Autónoma", "2026-01-02")])
        self.con.execute("INSERT INTO tiendas_apagadas VALUES ('hcpunk.com')")
        self.con.commit()
        self.con.close()
        con = db.conectar()
        self.addCleanup(con.close)
        quedan = {r["tienda"] for r in con.execute("SELECT DISTINCT tienda FROM ofertas")}
        self.assertEqual(quedan, {"Música Autónoma"})
        buscadas = {r[0] for r in con.execute("SELECT tienda FROM tiendas_buscadas")}
        self.assertEqual(buscadas, {"Música Autónoma"})
        self.assertEqual(con.execute("SELECT count(*) FROM tiendas_apagadas").fetchone()[0], 0)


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
