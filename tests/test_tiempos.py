import unittest
from types import SimpleNamespace

import cdtracker


def web(nombre):
    return SimpleNamespace(NOMBRE=nombre)


def discogs(nombre):
    return SimpleNamespace(NOMBRE=nombre, preparar=lambda n: None)


class PruebasTiempos(unittest.TestCase):
    def test_duracion_legible(self):
        self.assertEqual([cdtracker.duracion_txt(s) for s in (0.4, 8.24, 31, 59.6, 91, 3725)],
                         ["0,4 s", "8,2 s", "31 s", "1 min 00 s", "1 min 31 s", "62 min 05 s"])

    def test_resumen_separa_discogs_de_las_webs(self):
        tiendas = [web("Lenta"), web("Rápida"), discogs("D1"), discogs("D2")]
        tiempos = {"Lenta": [(0.0, 8.0)], "Rápida": [(0.0, 2.0)], "D1": [(0.0, 1.0)], "D2": [(80.0, 82.0)]}
        texto = cdtracker.resumen_tiempos(tiendas, tiempos, 91)
        self.assertIn("Búsqueda de 1 min 31 s.", texto)
        self.assertIn("Discogs (2 vendedores - 0 cached): 1 min 22 s", texto)
        self.assertLess(texto.index("Lenta 8,0 s"), texto.index("Rápida 2,0 s"))
        self.assertNotIn("D1 ", texto)  # los vendedores de Discogs no salen uno a uno

    def test_resumen_cuenta_los_vendedores_buscados_en_la_copia_guardada(self):
        tiendas = [discogs("D1"), discogs("D2"), discogs("D3")]
        tiempos = {n: [(0.0, 1.0)] for n in ("D1", "D2", "D3")}
        texto = cdtracker.resumen_tiempos(tiendas, tiempos, 5, copias={"D1", "D3", "Otra"})
        self.assertIn("Discogs (3 vendedores - 2 cached)", texto)

    def test_buscar_en_apunta_las_tiendas_que_usan_la_copia(self):
        import threading

        class T:
            NOMBRE, desde_copia = "T", True

            def buscar(self, artista, titulo):
                return []
        t, copias = T(), set()
        cdtracker._candados.setdefault(id(t), threading.Lock())
        cdtracker._buscar_en(t, {"artista": "a", "titulo": "b"}, {}, copias)
        self.assertEqual(copias, {"T"})

    def test_resumen_sin_discogs_ni_webs(self):
        self.assertEqual(cdtracker.resumen_tiempos([discogs("D1")], {}, 5), "Búsqueda de 5,0 s.")
        self.assertNotIn("Discogs", cdtracker.resumen_tiempos([web("A")], {"A": [(0.0, 1.0)]}, 5))


if __name__ == "__main__":
    unittest.main()
