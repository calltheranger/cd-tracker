import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cdtracker
import db
import portadas
import web


class Tienda:
    def __init__(self, nombre):
        self.NOMBRE = nombre
        self.busquedas = 0

    def buscar(self, artista, titulo):
        self.busquedas += 1
        return [{"tienda": self.NOMBRE, "producto_id": f"{self.NOMBRE}-{self.busquedas}",
                 "nombre": f"{artista} – {titulo}", "url": f"http://{self.NOMBRE.lower()}.es/x",
                 "precio": 1000, "en_stock": True, "formato": "CD", "sello": None}]


class PruebasParar(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def ejecutar(self, tiendas, parar=None):
        for t in tiendas:
            cdtracker._candados.setdefault(id(t), threading.Lock())
        with mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            return cdtracker.actualizar(self.con, log=lambda *_: None, tiendas=tiendas, parar=parar)

    def test_parar_deja_de_buscar_el_resto_de_discos(self):
        for artista in ("Primero", "Segundo", "Tercero"):
            db.anadir_disco(self.con, artista, "Disco")
        tienda = Tienda("Tienda")
        # Parar en cuanto el primer disco tenga su resultado guardado: todas las
        # búsquedas se lanzan de golpe, así que contar llamadas a buscar no vale.
        def parar():
            n = self.con.execute("SELECT COUNT(*) FROM ofertas").fetchone()[0]
            return n >= 1

        errores = self.ejecutar([tienda], parar=parar)
        self.assertEqual(errores, [])
        guardadas = self.con.execute("SELECT COUNT(*) FROM ofertas").fetchone()[0]
        self.assertEqual(guardadas, 1)                            # solo el primer disco llegó a guardarse
        self.assertEqual(db.tiendas_buscadas(self.con), set())    # parada a mitad: no se da por buscada
        errores = self.ejecutar([tienda])                         # sin parar: se acaba y se marca
        self.assertEqual(errores, [])
        guardadas = self.con.execute("SELECT COUNT(*) FROM ofertas").fetchone()[0]
        self.assertEqual(guardadas, 4)                            # 1 de la parada + los 3 discos completos
        self.assertEqual(db.tiendas_buscadas(self.con), {"Tienda"})

    def test_parar_no_guarda_ni_aparta_el_disco_a_mediad(self):
        db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        a, b, c = Tienda("A"), Tienda("B"), Tienda("C")
        llamadas = [0]

        def parar():   # deja buscar A y B; corta justo antes de esperar a C
            # (se llama al empezar cada disco y antes de esperar a cada tienda:
            #  1 de bucle + A + B + C = la cuarta es la de C)
            llamadas[0] += 1
            return llamadas[0] >= 4

        errores = self.ejecutar([a, b, c], parar=parar)
        self.assertEqual(errores, [])
        self.assertEqual((a.busquedas, b.busquedas, c.busquedas), (1, 1, 1))   # las tres llegaron a buscar
        guardadas = {f[0] for f in self.con.execute("SELECT tienda FROM ofertas")}   # pero solo A y B se guardaron
        self.assertEqual(guardadas, {"A", "B"})


class PruebasPararWeb(unittest.TestCase):
    def test_parar_sin_nada_en_curso_no_hace_nada(self):
        a = web.Actualizador()
        self.assertFalse(a.parar())
        self.assertFalse(a.estado()["parando"])

    def test_parar_descarta_lo_que_queda_en_cola(self):
        a = web.Actualizador()
        a._estado["en_curso"] = True
        a._cola = [None, 7]
        self.assertTrue(a.parar())
        self.assertTrue(a.estado()["parando"])
        self.assertEqual(a._cola, [])
        a._trabajar()   # el trabajo que se coja con la parada pendiente se descarta
        self.assertFalse(a.estado()["en_curso"])
        self.assertEqual(a._cola, [])

    def test_lo_pedido_despues_de_parar_anula_la_parada(self):
        a = web.Actualizador()
        dormido = threading.Event()
        hilo = threading.Thread(target=dormido.wait, args=(30,), daemon=True)
        hilo.start()
        self.addCleanup(lambda: (dormido.set(), hilo.join()))
        a._hilo = hilo            # como si ya estuviera trabajando
        a._estado["en_curso"] = True
        a._parar.set()
        a._cola = [None]
        with a._lock:
            a._arrancar()         # pedir() lo llama: lo nuevo anula la parada
        self.assertFalse(a._parar.is_set())
        self.assertEqual(a._cola, [None])


if __name__ == "__main__":
    unittest.main()
