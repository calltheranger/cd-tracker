import unittest
from unittest import mock

from tiendas import discogs


class PruebasTamanoDelVendedor(unittest.TestCase):
    def test_el_tamano_se_pregunta_una_sola_vez_entre_actualizaciones(self):
        t = discogs.TiendaDiscogs("Prueba", "prueba")
        with mock.patch.object(t, "_get", return_value={"pagination": {"items": 5000}}) as get:
            for _ in range(3):  # tres actualizaciones seguidas
                t.preparar(1)
                self.assertTrue(t._decidir())  # 1 disco < 50 páginas: disco a disco
        self.assertEqual(get.call_count, 1)

    def test_el_tamano_caduca(self):
        t = discogs.TiendaDiscogs("Prueba", "prueba")
        with mock.patch.object(t, "_get", return_value={"pagination": {"items": 50}}) as get:
            t.preparar(3)
            self.assertFalse(t._decidir())  # 1 página < 3 discos: se descarga el inventario
            t._n_items_t -= discogs.CACHE_TAMANO_SEGUNDOS + 1
            t.preparar(3)
            t._decidir()
        self.assertEqual(get.call_count, 2)


if __name__ == "__main__":
    unittest.main()
