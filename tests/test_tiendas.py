"""Que cada tienda esté bien registrada: con su ciudad en CIUDADES y su web en
WEBS, y la web de los vendedores de Discogs apuntando a su vendedor."""

import os
import unittest
from pathlib import Path
from unittest import mock

from tiendas import (CIUDADES, TIENDAS, WEBS, altafidelidad, bcore, bloodymary,
                     discmedi, discogs, discoscomix, disco100, dondisco, egebotiga,
                     fourskulls, jazzmessengers, lametralleta, marcapasos,
                     musica_autonoma, nakasha, ocho_mm, revolver, rotor, supersonic,
                     tremolo, underground, vinylora)

# Las tiendas con web propia: las únicas que hay en TIENDAS cuando no hay token de Discogs
CON_WEB_PROPIA = [t.tienda for t in (revolver, egebotiga, disco100, bcore, jazzmessengers,
                                     discmedi, altafidelidad, lametralleta, nakasha, ocho_mm,
                                     discoscomix, marcapasos, dondisco, tremolo, vinylora,
                                     fourskulls, supersonic, bloodymary, rotor, musica_autonoma,
                                     underground)]


def vendedores_discogs():
    return [v for v in vars(discogs).values() if isinstance(v, discogs.TiendaDiscogs)]


class PruebasRegistro(unittest.TestCase):
    def test_tiendas_con_web_propia_en_el_registro(self):
        for t in CON_WEB_PROPIA:
            self.assertIn(t.NOMBRE, CIUDADES, t.NOMBRE)
            self.assertIn(t.NOMBRE, WEBS, t.NOMBRE)

    def test_vendedores_de_discogs_en_el_registro(self):
        vendedores = vendedores_discogs()
        self.assertGreaterEqual(len(vendedores), 85)
        for v in vendedores:
            self.assertIn(v.NOMBRE, CIUDADES, v.NOMBRE)
            self.assertEqual(WEBS.get(v.NOMBRE),
                             f"https://www.discogs.com/seller/{v.vendedor}/profile?format=CD",
                             v.NOMBRE)

    def test_sin_nombres_repetidos(self):
        nombres = [t.NOMBRE for t in CON_WEB_PROPIA] + [v.NOMBRE for v in vendedores_discogs()]
        self.assertEqual(len(nombres), len(set(nombres)))

    def test_liquidator_no_se_borra_al_conectar(self):
        # Liquidator volvió como vendedor de Discogs con el mismo nombre: si siguiera
        # en TIENDAS_ELIMINADAS, conectar() borraría sus ofertas nuevas cada vez.
        import db
        self.assertNotIn("Liquidator", db.TIENDAS_ELIMINADAS)
        self.assertIn("Liquidator Music", db.TIENDAS_ELIMINADAS)

    def test_hcpunk_com_se_borra_al_conectar(self):
        # El vendedor de Discogs «hcpunk.com» (ABODS) salió del programa: la misma
        # tienda se busca ahora como Música Autónoma, con su web propia. Si algún día
        # volviera a llamarse así, habría que sacarlo de TIENDAS_ELIMINADAS (ver
        # Liquidator) para que conectar() no le borrara las ofertas.
        import db
        self.assertIn("hcpunk.com", db.TIENDAS_ELIMINADAS)

    def test_ningun_nombre_actual_esta_eliminado(self):
        # Si una tienda de las de ahora estuviera en TIENDAS_ELIMINADAS, conectar()
        # le borraría lo guardado en cada conexión (casi le pasa a Liquidator).
        import db
        nombres = [t.NOMBRE for t in CON_WEB_PROPIA] + [v.NOMBRE for v in vendedores_discogs()]
        for n in nombres:
            self.assertNotIn(n, db.TIENDAS_ELIMINADAS, n)

    def test_ningun_nombre_actual_es_un_renombrado(self):
        # «8mm Records» volvió (ahora como tienda con web propia): si siguiera en
        # TIENDAS_RENOMBRADAS (era el nombre antiguo del vendedor «8mm (Discogs)»),
        # conectar() le daría a esta tienda las ofertas guardadas del vendedor.
        import db
        nombres = [t.NOMBRE for t in CON_WEB_PROPIA] + [v.NOMBRE for v in vendedores_discogs()]
        for n in nombres:
            self.assertNotIn(n, db.TIENDAS_RENOMBRADAS, n)

    @unittest.skipUnless(discogs.hay_token(), "sin token de Discogs en las pruebas")
    def test_con_token_todos_los_vendedores_en_tiendas(self):
        en_tiendas = {t.NOMBRE for t in TIENDAS if isinstance(t, discogs.TiendaDiscogs)}
        self.assertEqual(en_tiendas, {v.NOMBRE for v in vendedores_discogs()})


class PruebasBuscarDiscogs(unittest.TestCase):
    # La respuesta de /database/search para los ejemplos del usuario: la edición de
    # un álbum con master (del álbum se guarda su master, no la edición) y la de
    # otro sin él (se guarda la propia edición, que es lo que tiene de mercado).
    ANGINE = {"results": [
        {"type": "release", "id": 9917664, "master_id": 4183758,
         "title": "Angine de Poitrine - Vol.II"}]}
    ELLIOTT = {"results": [
        {"type": "release", "id": 1097379, "master_id": 0,
         "title": "Elliott - Photorecording"}]}

    def buscar(self, artista, titulo, respuesta, token="x"):
        """Llama a buscar_discogs con la API y el token fingidos. Devuelve (master, edicion, api)."""
        con_token = mock.patch.dict(os.environ, {"DISCOGS_TOKEN": token})
        sin_archivo = mock.patch.object(discogs, "ARCHIVO_TOKEN", Path("/no-hay-token.txt"))
        con_api = mock.patch.object(discogs, "_api", return_value=respuesta) \
            if isinstance(respuesta, dict) else mock.patch.object(discogs, "_api", side_effect=respuesta)
        with con_token, sin_archivo, con_api as api:
            master, edicion = discogs.buscar_discogs(artista, titulo)
        return master, edicion, api

    def test_de_una_edicion_con_master_sale_el_master(self):
        master, edicion, api = self.buscar("Angine de Poitrine", "Vol.II", self.ANGINE)
        self.assertEqual(master, 4183758)
        self.assertIsNone(edicion)                 # el enlace es el del álbum, no el de la edición
        api.assert_called_once()
        ruta, params = api.call_args.args
        self.assertEqual(ruta, "/database/search")   # la búsqueda de ediciones es una petición
        self.assertEqual(params["type"], "release")
        self.assertIn("Angine de Poitrine Vol.II", params["q"])   # sin los signos que la cortan

    def test_de_una_edicion_sin_master_sale_la_edicion(self):
        # el ejemplo del usuario: «Elliott – Photorecording» no tiene master,
        # su mercado es el de la edición (discogs.com/sell/release/1097379)
        master, edicion, _ = self.buscar("Elliott", "Photorecording", self.ELLIOTT)
        self.assertIsNone(master)
        self.assertEqual(edicion, 1097379)

    def test_si_nada_encaja_devuelve_nada(self):
        respuesta = {"results": [{"type": "release", "id": 1, "master_id": 7, "title": "Otro Grupo - Otro Disco"},
                                 {"type": "release", "id": 2, "master_id": 8, "title": "Low - Secret Name"}]}
        master, edicion = self.buscar("Angine de Poitrine", "Vol.II", respuesta)[:2]
        self.assertIsNone(master)
        self.assertIsNone(edicion)   # mejor nada que el disco equivocado

    def test_un_resultado_que_no_es_edicion_no_cuenta(self):
        respuesta = {"results": [{"type": "artist", "id": 3, "title": "Angine de Poitrine"}]}
        master, edicion, _ = self.buscar("Angine de Poitrine", "Vol.II", respuesta)
        self.assertIsNone(master)
        self.assertIsNone(edicion)

    def test_un_fallo_de_la_api_devuelve_nada(self):
        master, edicion, _ = self.buscar("Angine de Poitrine", "Vol.II", RuntimeError("se fue la red"))
        self.assertIsNone(master)   # la web sigue funcionando: nunca lanza
        self.assertIsNone(edicion)

    def test_sin_token_no_hace_ninguna_peticion(self):
        master, edicion, api = self.buscar("Low", "Secret Name", self.ANGINE, token="")
        self.assertIsNone(master)
        self.assertIsNone(edicion)
        api.assert_not_called()
