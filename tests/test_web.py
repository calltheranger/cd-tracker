import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import db
import musicbrainz
import web

LOW = {"mbid": "m-low", "nombre": "Low", "aclaracion": "Duluth slowcore", "pais": "US",
       "anios": "1993–2022", "puntuacion": 100}
OTRO = {"mbid": "m-otro", "nombre": "Low", "aclaracion": "banda belga", "pais": "BE",
        "anios": "1980–1985", "puntuacion": 100}
DISCOS = [
    {"mbid": "rg1", "titulo": "Things We Lost in the Fire", "anio": 2001, "clase": "album"},
    {"mbid": "rg2", "titulo": "Secret Name", "anio": 1999, "clase": "album"},
    {"mbid": "rg3", "titulo": "Songs for a Dead Pilot", "anio": 2004, "clase": "ep"},
]


class RedirectNo(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class PruebasWeb(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.pedidos = []
        self.buscar = self.parchear("buscar_artistas", return_value=[LOW])
        self.parchear("candidato_claro", side_effect=lambda c: c[0] if len(c) == 1 else None)
        self.parchear("artista", return_value={k: LOW[k] for k in LOW if k != "puntuacion"})
        self.parchear("discografia", return_value=DISCOS)
        p = mock.patch.object(web.actualizador, "pedir",
                              side_effect=lambda i=None, nuevo=False: self.pedidos.append((i, nuevo)))
        p.start()
        self.addCleanup(p.stop)

    def parchear(self, nombre, **kw):
        p = mock.patch.object(musicbrainz, nombre, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def post(self, ruta, datos):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        hilo = threading.Thread(target=srv.serve_forever, daemon=True)
        hilo.start()

        def parar():
            srv.shutdown()
            srv.server_close()
            hilo.join()
        self.addCleanup(parar)
        cuerpo = urllib.parse.urlencode(datos, doseq=True).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{ruta}", cuerpo)
        opener = urllib.request.build_opener(RedirectNo)
        try:
            opener.open(req)
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, e.headers.get("Location")
        self.fail("se esperaba una redirección")

    def test_varios_candidatos_muestra_lista(self):
        self.buscar.return_value = [LOW, OTRO]
        h = web.pagina_artista(self.con, q="Low")
        for t in ("Duluth slowcore", "banda belga", "/artista?id=m-low", "/artista?id=m-otro"):
            self.assertIn(t, h)
        self.assertNotIn("Secret Name", h)

    def test_elegir_muestra_lista_aunque_haya_uno_claro(self):
        h = web.pagina_artista(self.con, q="Low", elegir=True)
        self.assertIn("/artista?id=m-low", h)
        self.assertNotIn("Secret Name", h)

    def test_candidato_claro_muestra_discografia(self):
        h = web.pagina_artista(self.con, q="Low")
        self.assertIn("Things We Lost in the Fire", h)
        self.assertIn("Secret Name", h)
        self.assertNotIn("Songs for a Dead Pilot", h)
        h = web.pagina_artista(self.con, mbid="m-low", ver={"ep"})
        self.assertIn("Songs for a Dead Pilot", h)

    def test_escapa_html(self):
        self.parchear("discografia", return_value=[
            {"mbid": "rgx", "titulo": '<b>Hola</b> & "más"', "anio": None, "clase": "album"}])
        h = web.pagina_artista(self.con, mbid="m-low")
        self.assertIn("&lt;b&gt;", h)
        self.assertNotIn("<b>Hola", h)

    def test_ya_lo_sigues(self):
        db.anadir_disco(self.con, "LOW", "things we lost in the fire")
        h = web.pagina_artista(self.con, mbid="m-low")
        self.assertIn("ya lo sigues", h)
        self.assertNotIn("value='rg1'", h)
        self.assertIn("value='rg2'", h)

    def test_musicbrainz_caido(self):
        self.buscar.side_effect = musicbrainz.ErrorMusicBrainz("x")
        self.assertIn("MusicBrainz no responde", web.pagina_artista(self.con, q="Low"))

    def test_sin_candidatos(self):
        self.buscar.return_value = []
        h = web.pagina_artista(self.con, q="zzz")
        self.assertIn("No he encontrado a ese artista", h)

    def test_seguir_anade_y_encola(self):
        codigo, destino = self.post("/seguir", {
            "artista": "Low", "rg": ["rg1", "rg2"], "titulo_rg1": "Things We Lost in the Fire",
            "anio_rg1": "2001", "titulo_rg2": "Secret Name", "anio_rg2": ""})
        self.assertEqual(codigo, 303)
        self.assertTrue(destino.startswith("/?msg="))
        filas = self.con.execute("SELECT id, mbid, anio FROM discos ORDER BY mbid").fetchall()
        self.assertEqual([(f["mbid"], f["anio"]) for f in filas], [("rg1", 2001), ("rg2", None)])
        self.assertEqual(self.pedidos, [(tuple(f["id"] for f in filas), True)])

    def test_seguir_recupera_sin_resultados(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        db.apartar_sin_resultados(self.con, i)
        self.post("/seguir", {"artista": "Low", "rg": "rg2", "titulo_rg2": "Secret Name", "anio_rg2": "1999"})
        fila = self.con.execute("SELECT sin_resultados FROM discos WHERE id=?", (i,)).fetchone()
        self.assertIsNone(fila["sin_resultados"])

    def test_todas_las_cajas_tienen_boton_limpiar(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        h = web.pagina(self.con)
        cajas = h.split("<div class='caja'>")[1:]
        self.assertGreaterEqual(len(cajas), 4)
        for c in cajas:
            self.assertIn("class='limpiar'", c.split("</div>")[0])

    def test_seguir_sin_marcar(self):
        codigo, destino = self.post("/seguir", {"artista": "Low"})
        self.assertEqual((codigo, destino), (303, "/"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM discos").fetchone()[0], 0)
        self.assertEqual(self.pedidos, [])


if __name__ == "__main__":
    unittest.main()
