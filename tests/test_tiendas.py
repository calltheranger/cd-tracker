"""Que cada tienda esté bien registrada: con su ciudad en CIUDADES y su web en
WEBS, y la web de los vendedores de Discogs apuntando a su vendedor."""

import unittest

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
        # TIENDAS_RENOMBRADAS (era el nombre antiguo del vendedor «8mm Recs»),
        # conectar() le daría a esta tienda las ofertas guardadas del vendedor.
        import db
        nombres = [t.NOMBRE for t in CON_WEB_PROPIA] + [v.NOMBRE for v in vendedores_discogs()]
        for n in nombres:
            self.assertNotIn(n, db.TIENDAS_RENOMBRADAS, n)

    @unittest.skipUnless(discogs.hay_token(), "sin token de Discogs en las pruebas")
    def test_con_token_todos_los_vendedores_en_tiendas(self):
        en_tiendas = {t.NOMBRE for t in TIENDAS if isinstance(t, discogs.TiendaDiscogs)}
        self.assertEqual(en_tiendas, {v.NOMBRE for v in vendedores_discogs()})
