"""Copias de seguridad diarias de la base de datos."""

import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import copias
import db
import inventarios
import web

HOY = f"cdtracker-{date.today().isoformat()}.db"


class PruebasCopias(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.datos = Path(carpeta.name)
        original = db.DB_PATH
        db.DB_PATH = self.datos / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        entorno = mock.patch.dict(os.environ)
        entorno.start()
        self.addCleanup(entorno.stop)
        os.environ.pop("CDTRACKER_COPIAS", None)
        self.con = db.conectar()
        self.addCleanup(self.con.close)

    def con_un_disco(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, i, {"tienda": "Tremolo", "producto_id": "1", "nombre": "x", "url": "u", "precio": 1500, "en_stock": True})
        self.con.commit()

    def viejas(self, *dias):
        (self.datos / "copias").mkdir(exist_ok=True)
        for d in dias:
            (self.datos / "copias" / f"cdtracker-2026-12-{d:02d}.db").write_bytes(b"vieja")

    def nombres(self):
        return sorted(f.name for f in (self.datos / "copias").iterdir())

    def test_la_copia_sirve_para_restaurar_y_no_lleva_los_inventarios(self):
        self.con_un_disco()
        inventarios.guardar("vendedor", 1, [{"id": 1}])
        ruta = copias.hacer()
        self.assertEqual(self.nombres(), [HOY])
        db.DB_PATH = ruta   # como si se hubiera puesto en lugar de cdtracker.db
        restaurada = db.conectar()
        self.addCleanup(restaurada.close)
        self.assertEqual(web.datos(restaurada)[0]["mejor"]["precio"], 1500)
        self.assertIsNone(inventarios.leer("vendedor"))

    def test_la_base_original_no_se_toca(self):
        self.con_un_disco()
        inventarios.guardar("vendedor", 1, [{"id": 1}])
        copias.hacer()
        self.assertIsNotNone(inventarios.leer("vendedor"))

    def test_se_quedan_las_siete_ultimas_y_no_se_toca_nada_mas(self):
        self.con_un_disco()
        self.viejas(*range(1, 10))
        otros = ["cdtracker-antes-de-nochevieja.db", "notas.txt"]
        for n in otros:
            (self.datos / "copias" / n).write_text("mío")
        copias.hacer()
        self.assertEqual(self.nombres(), sorted([f"cdtracker-2026-12-{d:02d}.db" for d in range(4, 10)] + [HOY] + otros))

    def test_una_lista_vacia_no_echa_a_las_copias_buenas(self):
        self.viejas(*range(1, 9))
        self.assertIsNone(copias.hacer())
        self.assertEqual(len(self.nombres()), 8)

    def test_si_falla_a_medias_la_copia_anterior_sigue_entera(self):
        self.con_un_disco()
        copias.hacer()
        antes = (self.datos / "copias" / HOY).read_bytes()
        db.DB_PATH.write_bytes(b"esto no es una base de datos" * 100)
        with self.assertLogs("cdtracker", level="ERROR"):
            copias.hacer_y_registrar()   # no para la app
        self.assertEqual((self.datos / "copias" / HOY).read_bytes(), antes)
        self.assertEqual(self.nombres(), [HOY])   # y no deja restos

    def test_al_arrancar_solo_si_falta_la_de_hoy(self):
        self.con_un_disco()
        with self.assertLogs("cdtracker", level="INFO"):
            copias.al_arrancar()
        with mock.patch.object(copias, "hacer", side_effect=AssertionError("ya está hecha")):
            copias.al_arrancar()

    def test_se_pueden_guardar_en_otra_carpeta(self):
        self.con_un_disco()
        os.environ["CDTRACKER_COPIAS"] = str(self.datos / "usb" / "cd")
        self.assertEqual(copias.hacer(), self.datos / "usb" / "cd" / HOY)

    def test_mientras_otro_guarda(self):
        self.con_un_disco()
        self.con.execute("UPDATE discos SET anio=1999")   # a medias, sin confirmar
        copia = sqlite3.connect(copias.hacer())
        self.addCleanup(copia.close)
        self.assertIsNone(copia.execute("SELECT anio FROM discos").fetchone()[0])

    def test_exportar_dice_donde_estan(self):
        self.con_un_disco()
        self.assertIn("aún no hay ninguna", web.pagina_exportar(self.con))
        copias.hacer()
        self.assertIn("1 guardada; la última, del", web.pagina_exportar(self.con))


if __name__ == "__main__":
    unittest.main()
