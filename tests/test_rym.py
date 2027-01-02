"""Enlace del nombre del artista a su página de Rate Your Music, averiguada en MusicBrainz."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import musicbrainz
import web

ALBUM = "11111111-1111-1111-1111-111111111111"
RESPUESTAS = {
    f"release-group/{ALBUM}": {"artist-credit": [{"name": "AC/DC", "artist": {"id": "acdc"}}]},
    "artist/acdc": {"relations": [{"url": {"resource": "https://www.discogs.com/artist/84752"}},
                                  {"url": {"resource": "http://rateyourmusic.com/artist/ac_dc/"}}]},
}


class PruebasRym(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def resolver(self, respuestas):
        self.pedidas = []

        def pedir(ruta, params):
            self.pedidas.append(ruta)
            r = respuestas[ruta]
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(musicbrainz, "pedir", side_effect=pedir):
            return web.resolver_rym(self.con)

    def test_se_llega_a_la_pagina_por_el_album_y_se_guarda(self):
        i = db.anadir_disco(self.con, "AC/DC", "Back in Black", mbid=ALBUM)
        db.anadir_disco(self.con, "AC/DC", "Powerage")          # mismo artista: se pregunta una vez
        self.assertIn("rateyourmusic.com/search?searchterm=AC%2FDC&amp;searchtype=a'", web.pagina(self.con))
        self.assertEqual(self.resolver(RESPUESTAS), 1)
        self.assertEqual(self.pedidas, [f"release-group/{ALBUM}", "artist/acdc"])
        for html in (web.pagina(self.con), web.pagina_disco(self.con, i)):
            self.assertIn("<a class='rym' href='https://rateyourmusic.com/artist/ac_dc' target='_blank'", html)
            self.assertNotIn("rateyourmusic.com/search", html)
        self.resolver({})                                       # ya guardada: no se pide nada
        self.assertEqual(self.pedidas, [])

    def test_si_musicbrainz_no_la_tiene_no_se_insiste_hasta_pasado_un_mes(self):
        db.anadir_disco(self.con, "AC/DC", "Back in Black", mbid=ALBUM)
        sin_rym = {**RESPUESTAS, "artist/acdc": {"relations": []}}
        self.assertEqual(self.resolver(sin_rym), 0)
        self.assertIn("rateyourmusic.com/search?", web.pagina(self.con))
        self.resolver({})
        self.assertEqual(self.pedidas, [])
        self.con.execute("UPDATE rym SET mirado='2020-01-01T00:00:00'")
        self.assertEqual(self.resolver(RESPUESTAS), 1)

    def test_un_fallo_de_red_no_se_apunta_como_que_no_existe(self):
        db.anadir_disco(self.con, "AC/DC", "Back in Black", mbid=ALBUM)
        with self.assertRaises(musicbrainz.ErrorMusicBrainz):
            self.resolver({**RESPUESTAS, "artist/acdc": musicbrainz.ErrorMusicBrainz("sin red")})
        self.assertEqual(db.enlaces_rym(self.con), {})

    def test_un_album_que_ya_no_existe_no_frena_a_los_demas(self):
        db.anadir_disco(self.con, "Viejo", "Disco", mbid="otro")
        db.anadir_disco(self.con, "AC/DC", "Back in Black", mbid=ALBUM)
        self.assertEqual(self.resolver({**RESPUESTAS, "release-group/otro": musicbrainz.ErrorMusicBrainz("404", 404)}), 1)

    def test_si_musicbrainz_esta_saturado_se_espera_cada_vez_mas_y_se_cuenta_una_vez(self):
        for n in range(3):
            db.anadir_disco(self.con, f"Artista {n}", "Disco")
        vueltas, saturado = web.VueltasRym(), musicbrainz.ErrorMusicBrainz("MusicBrainz respondió 503", 503)
        with self.assertLogs("cdtracker", level="INFO") as registrado:
            with mock.patch.object(web, "resolver_rym", side_effect=saturado):
                self.assertEqual([vueltas.vuelta() // 60 for _ in range(6)], [2, 5, 15, 30, 30, 30])
            self.assertEqual(len(registrado.output), 1)
            self.assertIn("respondió 503. Faltan 3 artista(s)", registrado.output[0])

            def avanza_y_falla():
                db.guardar_rym(self.con, "artista 0", None)
                raise saturado
            with mock.patch.object(web, "resolver_rym", side_effect=avanza_y_falla):
                self.assertEqual(vueltas.vuelta(), 120)        # ha averiguado uno: vuelve a insistir antes
            with mock.patch.object(web, "resolver_rym", return_value=0):
                self.assertEqual(vueltas.vuelta(), web.RYM_CADA)
                self.assertEqual(vueltas.vuelta(), web.RYM_CADA)
        self.assertEqual(len(registrado.output), 2)
        self.assertIn("Faltan 2 artista(s); MusicBrainz vuelve a responder", registrado.output[1])

    def test_solo_valen_paginas_de_artista_de_rym(self):
        for recurso, esperado in (("https://rateyourmusic.com/artist/the-cure", "https://rateyourmusic.com/artist/the-cure"),
                                  ("https://rateyourmusic.com/release/album/x/y", None),
                                  ("https://otra.example/rateyourmusic.com/artist/x", None),
                                  ("https://rateyourmusic.com/artist/x'onclick='y", None)):
            with mock.patch.object(musicbrainz, "pedir", return_value={"relations": [{"url": {"resource": recurso}}]}):
                self.assertEqual(musicbrainz.enlace_rym("x"), esperado, recurso)


if __name__ == "__main__":
    unittest.main()
