"""Aviso de tiendas que daban resultados y han dejado de darlos."""

import http.client
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import cdtracker
import db
import portadas
import salud
import web


class Tienda:
    def __init__(self, nombre, hay=True):
        self.NOMBRE, self.hay = nombre, hay
        cdtracker._candados.setdefault(id(self), threading.Lock())

    def buscar(self, artista, titulo):
        if self.hay == "falla":
            raise RuntimeError("caída")
        return [{"tienda": self.NOMBRE, "producto_id": titulo, "nombre": titulo, "url": "u", "precio": 1000,
                 "en_stock": True}] if self.hay is True or titulo == self.hay else []


class PruebasSalud(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.discos = [db.anadir_disco(self.con, "Low", t) for t in ("Uno", "Dos", "Tres", "Cuatro")]
        self.tremolo, self.otra = Tienda("Tremolo"), Tienda("Disco 100")
        self.registro = []

    def actualizar(self, veces=1, **kw):
        with mock.patch.object(cdtracker, "TIENDAS", [self.tremolo, self.otra]), \
                mock.patch.object(cdtracker, "REINTENTO_SEGUNDOS", 0), \
                mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            for _ in range(veces):
                cdtracker.actualizar(self.con, log=self.registro.append, **kw)

    def rotas(self):
        return [(r["tienda"], r["discos"]) for r in salud.rotas(self.con)]

    def test_avisa_a_la_segunda_actualizacion_sin_nada_y_se_quita_al_volver(self):
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar()
        self.assertEqual(self.rotas(), [])            # una vez puede ser un mal rato
        self.actualizar()
        self.assertEqual(self.rotas(), [("Tremolo", 4)])
        self.assertEqual(sum("Tremolo daba resultados" in l for l in self.registro), 1)
        html = web.pagina(self.con)
        self.assertIn("<b>Tremolo</b> encontraba 4 de tus discos y lleva 2 actualizaciones sin encontrar ninguno", html)
        self.assertIn("haya cambiado su web", html)
        self.actualizar()
        self.assertEqual(sum("Tremolo daba resultados" in l for l in self.registro), 1)   # al registro, una vez
        self.tremolo.hay = "Uno"                      # con que encuentre uno, la web se lee bien
        self.actualizar()
        self.assertEqual(self.rotas(), [])
        self.assertNotIn("class='rotas'", web.pagina(self.con))

    def test_con_pocos_discos_es_que_se_han_vendido(self):
        self.tremolo.hay = "Uno"
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar(4)
        self.assertEqual(self.rotas(), [])

    def test_si_dejas_de_seguir_los_discos_que_tenia_no_hay_aviso(self):
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar(2)
        for i in self.discos[:2]:
            db.borrar_disco(self.con, i)
        self.assertEqual(self.rotas(), [])

    def test_detecta_una_que_ya_estaba_rota_antes_de_existir_el_aviso(self):
        self.actualizar()
        self.con.execute("DELETE FROM salud_tiendas")   # base de una versión anterior
        self.tremolo.hay = False
        self.actualizar(2)
        self.assertEqual(self.rotas(), [("Tremolo", 4)])

    def test_avisa_si_falla_con_todo_tres_veces_seguidas(self):
        self.tremolo.hay = "falla"
        self.actualizar(2)
        self.assertEqual(self.rotas(), [])
        self.actualizar()
        self.assertIn("no ha respondido con ninguno de tus discos en las 3 últimas", web.pagina(self.con))

    def test_sin_internet_no_se_culpa_a_las_tiendas(self):
        self.tremolo.hay = self.otra.hay = "falla"
        self.actualizar(5)
        self.assertEqual(self.rotas(), [])

    def test_buscar_un_solo_disco_no_cuenta(self):
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar(5, solo_disco=self.discos[0])
        self.assertEqual(self.rotas(), [])

    def test_apagada_no_avisa_y_entendido_lo_quita_hasta_que_vuelva_a_pasar(self):
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar(2)
        db.apagar_tiendas(self.con, ["Tremolo"])
        self.assertEqual(self.rotas(), [])
        db.apagar_tiendas(self.con, [])
        servidor = web.Servidor(("127.0.0.1", 0), web.Handler)
        self.addCleanup(servidor.server_close)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=5)
        c.request("POST", "/tienda_vista", urllib.parse.urlencode({"tienda": "Tremolo"}),
                  {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(c.getresponse().status, 303)
        c.close()
        self.actualizar(3)
        self.assertEqual(self.rotas(), [])
        self.tremolo.hay = True
        self.actualizar()
        self.tremolo.hay = False
        self.actualizar(2)
        self.assertEqual(self.rotas(), [("Tremolo", 4)])

    def test_con_muchas_va_plegado(self):
        for t in ("Tremolo", "Disco 100", "Revólver", "Nakasha"):
            self.con.execute("INSERT INTO salud_tiendas VALUES (?,'[]','2026-12-28T00:00:00',0,3)", (t,))
        self.assertIn("<summary>4 tiendas han dejado de dar resultados</summary>", web.pagina(self.con))


if __name__ == "__main__":
    unittest.main()
