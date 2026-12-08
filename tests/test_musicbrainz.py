import io
import json
import threading
import unittest
import urllib.error
import urllib.parse
from unittest import mock

import musicbrainz


class PruebasMusicBrainz(unittest.TestCase):
    def setUp(self):
        # Nunca se toca la red: _descargar devuelve lo que diga self.respuesta
        self.urls = []
        self.respuesta = lambda url: {}
        parche = mock.patch.object(musicbrainz, "_descargar", self._falsa)
        parche.start()
        self.addCleanup(parche.stop)
        pausa = mock.patch.object(musicbrainz, "PAUSA", 0)
        pausa.start()
        self.addCleanup(pausa.stop)
        musicbrainz._cache.clear()

    def _falsa(self, url):
        self.urls.append(url)
        return json.dumps(self.respuesta(url)).encode()

    def test_buscar_artistas_escapa_comillas(self):
        musicbrainz.buscar_artistas('Say "Hi"')
        consulta = urllib.parse.parse_qs(urllib.parse.urlparse(self.urls[0]).query)["query"][0]
        self.assertIn('artist:"Say \\"Hi\\""', consulta)

    def test_buscar_artistas_campos(self):
        artista = {"id": "abc", "name": "Low", "disambiguation": "Duluth band", "country": "US",
                   "life-span": {"begin": "1993", "end": "2022"}, "score": 100}
        self.respuesta = lambda url: {"artists": [artista]}
        self.assertEqual(musicbrainz.buscar_artistas("Low"), [
            {"mbid": "abc", "nombre": "Low", "aclaracion": "Duluth band", "pais": "US",
             "anios": "1993–2022", "puntuacion": 100}])
        artista["life-span"] = {"begin": "1993"}
        musicbrainz._cache.clear()
        self.assertEqual(musicbrainz.buscar_artistas("Low")[0]["anios"], "desde 1993")

    def test_candidato_claro(self):
        primero = {"nombre": "Low", "puntuacion": 100}
        self.assertIs(musicbrainz.candidato_claro([primero, {"nombre": "Otro", "puntuacion": 45}]), primero)
        self.assertIsNone(musicbrainz.candidato_claro(
            [{"nombre": "A", "puntuacion": 100}, {"nombre": "B", "puntuacion": 100}]))
        self.assertIsNone(musicbrainz.candidato_claro([]))

    def test_candidato_claro_homonimos(self):
        self.assertIsNone(musicbrainz.candidato_claro(
            [{"nombre": "Nirvana", "puntuacion": 100}, {"nombre": "Nirvana", "puntuacion": 75}]))
        low = {"nombre": "Low", "puntuacion": 100}
        self.assertIs(musicbrainz.candidato_claro([low, {"nombre": "Down Low", "puntuacion": 89}]), low)

    def test_discografia_clasifica_y_ordena(self):
        def rg(id, titulo, fecha, primario, secundarios=()):
            return {"id": id, "title": titulo, "first-release-date": fecha,
                    "primary-type": primario, "secondary-types": list(secundarios)}
        self.respuesta = lambda url: {"release-group-count": 6, "release-groups": [
            rg("1", "Album 2001", "2001-05-01", "Album"),
            rg("2", "EP 1996", "1996", "EP"),
            rg("3", "Directo", "2005-01", "Album", ["Live"]),
            rg("4", "Recopilatorio", "", "Album", ["Compilation"]),
            rg("5", "BSO", "2003", "Album", ["Soundtrack"]),
            rg("6", "Aaa sin fecha", "", "Album"),
        ]}
        res = musicbrainz.discografia("xyz")
        self.assertEqual([(d["titulo"], d["anio"], d["clase"]) for d in res], [
            ("EP 1996", 1996, "ep"),
            ("Album 2001", 2001, "album"),
            ("Directo", 2005, "directo"),
            ("Aaa sin fecha", None, "album"),
            ("Recopilatorio", None, "recopilatorio"),
        ])

    def test_discografia_pagina(self):
        def respuesta(url):
            offset = int(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["offset"][0])
            n = min(100, 150 - offset)
            return {"release-group-count": 150, "release-groups": [
                {"id": f"{offset + i}", "title": f"Disco {offset + i}", "first-release-date": "2000",
                 "primary-type": "Album", "secondary-types": []} for i in range(n)]}
        self.respuesta = respuesta
        self.assertEqual(len(musicbrainz.discografia("xyz")), 150)
        offsets = [urllib.parse.parse_qs(urllib.parse.urlparse(u).query)["offset"][0] for u in self.urls]
        self.assertEqual(offsets, ["0", "100"])

    def test_discografia_limita_paginas(self):
        def respuesta(url):
            offset = int(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["offset"][0])
            return {"release-group-count": 1500, "release-groups": [
                {"id": f"{offset + i}", "title": f"Disco {offset + i}", "first-release-date": "2000",
                 "primary-type": "Album", "secondary-types": []} for i in range(100)]}
        self.respuesta = respuesta
        discos = musicbrainz.discografia("xyz")
        self.assertEqual(len(self.urls), 5)
        self.assertEqual(len(discos), 500)
        self.assertTrue(discos.truncada)

    def test_discografia_completa_no_esta_truncada(self):
        self.respuesta = lambda url: {"release-group-count": 0, "release-groups": []}
        self.assertFalse(musicbrainz.discografia("xyz").truncada)

    def test_cache_no_espera_al_lock(self):
        self.respuesta = lambda url: {"artists": []}
        musicbrainz.pedir("artist", {"query": "x"})
        resultado = []
        with musicbrainz._lock:      # como si el actualizador estuviera descargando
            hilo = threading.Thread(
                target=lambda: resultado.append(musicbrainz.pedir("artist", {"query": "x"})))
            hilo.start()
            hilo.join(2)
            self.assertFalse(hilo.is_alive(), "un acierto de caché se quedó esperando al lock")
        hilo.join()
        self.assertEqual(resultado, [{"artists": []}])
        self.assertEqual(len(self.urls), 1)

    def test_cache_descarta_caducadas(self):
        musicbrainz._cache[("viejo", ())] = (-10 ** 9, {})
        self.respuesta = lambda url: {"artists": []}
        musicbrainz.pedir("artist", {"query": "x"})
        self.assertNotIn(("viejo", ()), musicbrainz._cache)

    def test_404_lleva_codigo(self):
        def falla(url):
            raise urllib.error.HTTPError(url, 404, "no", None, io.BytesIO())
        with mock.patch.object(musicbrainz, "_descargar", falla):
            with self.assertRaises(musicbrainz.ErrorMusicBrainz) as c:
                musicbrainz.pedir("artist/x", {})
        c.exception.__cause__.close()
        self.assertEqual(c.exception.codigo, 404)

    def test_error_de_red(self):
        def falla(url):
            raise urllib.error.URLError("sin red")
        with mock.patch.object(musicbrainz, "_descargar", falla):
            with self.assertRaises(musicbrainz.ErrorMusicBrainz):
                musicbrainz.pedir("artist", {"query": "x"})


if __name__ == "__main__":
    unittest.main()
