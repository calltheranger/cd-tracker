import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cdtracker
import registro
import web


class PruebasRegistro(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "cdtracker.log"
        self.addCleanup(self._quitar_manejadores)

    @staticmethod
    def _quitar_manejadores():
        for h in list(registro.log.handlers):
            h.close()
            registro.log.removeHandler(h)

    def test_escribe_en_el_archivo_y_no_se_duplica_al_iniciar_dos_veces(self):
        registro.iniciar(self.ruta)
        registro.iniciar(self.ruta)
        registro.log.info("hola")
        for h in registro.log.handlers:
            h.flush()
        self.assertEqual(sum("hola" in l for l in registro.ultimas_lineas(self.ruta)), 1)

    def test_ultimas_lineas_solo_las_ultimas(self):
        self.ruta.write_text("\n".join(f"línea {i}" for i in range(10)), encoding="utf-8")
        self.assertEqual(registro.ultimas_lineas(self.ruta, 3), ["línea 7", "línea 8", "línea 9"])
        self.assertEqual(registro.ultimas_lineas(self.ruta.with_name("no-existe.log")), [])

    def test_los_ficheros_abiertos_se_consultan_sin_fallar(self):
        abiertos = registro.ficheros_abiertos()
        self.assertTrue(abiertos is None or (abiertos[0] > 0 and abiertos[1] > 0))
        registro.subir_limite_ficheros()   # no debe lanzar nada aunque el sistema no deje

    def test_pagina_del_registro_escapa_el_html(self):
        self.ruta.write_text("ERROR <script>alert(1)</script>", encoding="utf-8")
        with mock.patch.object(web, "RUTA_REGISTRO", self.ruta):
            html = web.pagina_registro()
        self.assertIn("&lt;script&gt;alert(1)", html)
        self.assertEqual(html.count("<script>"), 1)   # solo el del tema

    def test_avisos_y_errores_salen_en_rojo_con_su_detalle(self):
        lineas = ["2026-12-22 10:00:00 INFO    todo bien",
                  "2026-12-22 10:00:01 WARNING Portada <b>: falló",
                  "2026-12-22 10:00:02 ERROR   Error atendiendo",
                  "Traceback (most recent call last):",
                  "2026-12-22 10:00:03 INFO    otra vez bien"]
        html = web.registro_html(lineas).split("\n")
        self.assertEqual([l.startswith("<span class='mal'>") for l in html], [False, True, True, True, False])
        self.assertIn("&lt;b&gt;", html[1])   # y escapado

    def test_la_consola_pinta_de_rojo_los_avisos_y_errores_y_no_el_resto(self):
        formato = registro.FormatoColor("%(levelname)s %(message)s")
        def linea(nivel):
            return formato.format(logging.LogRecord("x", nivel, "f", 1, "m", None, None))
        self.assertEqual(linea(logging.INFO), "INFO m")
        self.assertEqual(linea(logging.WARNING), "\033[31mWARNING m\033[0m")
        self.assertTrue(linea(logging.ERROR).startswith("\033[31m"))

    def test_el_registro_guarda_avisos_y_errores_pero_no_las_tiendas_sin_nada(self):
        with self.assertLogs("cdtracker", level="DEBUG") as capturado:
            web._registrar("  ERROR Tapiman: no responde")
            web._registrar("  AVISO Portada de Low: falló")
            web._registrar("Low – Secret Name @ Bebsi: 0 resultado(s)")
            web._registrar("Low – Secret Name @ Bebsi: 2 resultado(s)")
        niveles = [r.levelno for r in capturado.records]
        self.assertEqual(niveles, [logging.ERROR, logging.WARNING, logging.DEBUG, logging.INFO])


class PruebasFalloDeDatos(unittest.TestCase):
    def test_si_la_base_de_datos_no_abre_la_pagina_lo_dice_y_apunta_al_registro(self):
        import http.client
        import sqlite3
        import threading
        servidor = web.Servidor(("127.0.0.1", 0), web.Handler)
        self.addCleanup(servidor.server_close)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.shutdown)
        with mock.patch.object(web.db, "conectar", side_effect=sqlite3.OperationalError("unable to open database file")), \
                self.assertLogs("cdtracker", level="ERROR"):
            conexion = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=5)
            conexion.request("GET", "/")
            respuesta = conexion.getresponse()
            cuerpo = respuesta.read().decode("utf-8")
        self.assertEqual(respuesta.status, 500)
        self.assertIn("unable to open database file", cuerpo)
        self.assertIn("href='/registro'", cuerpo)


class PruebasLimiteDeHilos(unittest.TestCase):
    def test_las_busquedas_usan_un_maximo_de_hilos(self):
        import db
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "p.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        con = db.conectar()
        self.addCleanup(con.close)
        db.anadir_disco(con, "Low", "Secret Name")
        tiendas = [mock.Mock(NOMBRE=f"T{i}", spec=["NOMBRE", "buscar"], buscar=lambda a, t: []) for i in range(200)]
        for t in tiendas:
            cdtracker._candados.setdefault(id(t), __import__("threading").Lock())
        pools = []
        real = cdtracker.ThreadPoolExecutor
        with mock.patch.object(cdtracker, "TIENDAS", tiendas), \
                mock.patch.object(cdtracker, "ThreadPoolExecutor", side_effect=lambda **kw: pools.append(kw) or real(**kw)), \
                mock.patch.object(cdtracker.portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(cdtracker.portadas, "actualizar_anio", return_value=None):
            cdtracker.actualizar(con, log=lambda *_: None)
        self.assertEqual(pools[0]["max_workers"], cdtracker.MAX_HILOS)


if __name__ == "__main__":
    unittest.main()
