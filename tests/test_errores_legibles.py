"""Los fallos de tiendas que llegan sin datos se explican con palabras sencillas.
Si una tienda responde algo que no es JSON (una página de error HTML, una
respuesta vacía...), el aviso de la web no debe ser el mensaje crudo de Python
«Expecting value: line 1 column 1 (char 0)»: no dice qué pasa ni de quién es
la culpa. El detalle técnico se queda en el registro, entre corchetes."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cdtracker
import db
import portadas


class TiendaSinJson:
    """Una tienda que falla siempre respondiendo algo que no es JSON."""

    def __init__(self, nombre, cuerpo):
        self.NOMBRE = nombre
        self.cuerpo = cuerpo

    def buscar(self, artista, titulo):
        raise json.JSONDecodeError("Expecting value", self.cuerpo, 0)


class TiendaRota:
    """Una tienda que falla con una excepción cualquiera."""

    def __init__(self, nombre):
        self.NOMBRE = nombre

    def buscar(self, artista, titulo):
        raise RuntimeError("pum")


PAGINA_DE_ERROR = "<html><body>Service Temporarily Unavailable</body></html>"


class PruebasErroresLegibles(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.lineas = []

    def ejecutar(self, tiendas):
        for t in tiendas:
            cdtracker._candados.setdefault(id(t), threading.Lock())
        with mock.patch.object(cdtracker, "TIENDAS", tiendas), \
                mock.patch.object(portadas, "actualizar_portada", return_value=None), \
                mock.patch.object(portadas, "actualizar_anio", return_value=None):
            return cdtracker.actualizar(self.con, log=self.lineas.append)

    def linea_de_error(self):
        return next(l for l in self.lineas if "ERROR" in l)

    def test_una_pagina_de_error_no_sale_como_json_crudo(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        tiendas = [TiendaSinJson("BCore Disc", PAGINA_DE_ERROR)]
        errores = self.ejecutar(tiendas)
        self.assertEqual(errores, ["BCore Disc / Minutemen – Introducing The Minutemen: "
                                   "su web ha devuelto una página de error en lugar de los datos "
                                   "(suele ser un fallo temporal; se volverá a buscar)"])

    def test_una_respuesta_vacia_tambien_se_explica(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        errores = self.ejecutar([TiendaSinJson("BCore Disc", "")])
        self.assertEqual(errores[0].causa,
                         "su web no ha devuelto nada (suele ser un fallo temporal; se volverá a buscar)")

    def test_unos_datos_ilegibles_tambien_se_explican(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        errores = self.ejecutar([TiendaSinJson("BCore Disc", "esto no es json")])
        self.assertEqual(errores[0].causa,
                         "su web ha devuelto datos que no se pueden leer "
                         "(suele ser un fallo temporal; se volverá a buscar)")

    def test_el_registro_guarda_el_detalle_tecnico(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        self.ejecutar([TiendaSinJson("BCore Disc", PAGINA_DE_ERROR)])
        linea = self.linea_de_error()
        self.assertIn("su web ha devuelto una página de error en lugar de los datos", linea)
        self.assertIn("[Expecting value: line 1 column 1 (char 0)]", linea)

    def test_el_aviso_de_la_web_agrupa_por_tienda_con_la_causa_legible(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        errores = self.ejecutar([TiendaSinJson("BCore Disc", PAGINA_DE_ERROR)])
        self.assertEqual(cdtracker.agrupar_errores(errores),
                         ["BCore Disc: su web ha devuelto una página de error en lugar de los datos "
                          "(suele ser un fallo temporal; se volverá a buscar). 2 discos sin actualizar."])

    def test_los_fallos_sin_causa_conocida_siguen_mostrandose_igual(self):
        db.anadir_disco(self.con, "Minutemen", "Introducing The Minutemen")
        errores = self.ejecutar([TiendaRota("Rota")])
        self.assertEqual([str(e) for e in errores],
                         ["Rota / Minutemen – Introducing The Minutemen: pum"])
        self.assertEqual(self.linea_de_error().count("pum"), 1)  # sin detalle repetido

    def test_los_fallos_de_conexion_de_antes_siguen_igual(self):
        self.assertEqual(cdtracker.causa_legible(TimeoutError()), "su web no ha respondido a tiempo")
        self.assertEqual(cdtracker.causa_legible(OSError(-2, "Name or service not known")),
                         "no se encuentra su web (¿falla la conexión a internet?)")


if __name__ == "__main__":
    unittest.main()
