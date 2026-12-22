import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import db
import inventarios
import web
from tiendas import discogs

ARTICULO = {
    "id": 11, "uri": "https://www.discogs.com/sell/item/11", "status": "For Sale", "condition": "Mint (M)",
    "price": {"value": 9.5, "currency": "EUR"}, "comments": "texto largo que no hace falta", "seller": {"username": "x"},
    "release": {"format": "CD, Album", "artist": "Low", "title": "Secret Name", "label": "Vernon Yard",
                "thumbnail": "t.jpg", "year": 1999, "catalog_number": "VY-1"},
}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.vendedor = discogs.TiendaDiscogs("Prueba", "prueba")


class PruebasInventarios(Base):
    def test_guardar_y_leer(self):
        self.assertIsNone(inventarios.leer("a"))
        inventarios.guardar("a", 2, [{"id": 1, "título": "ñ"}], ahora=1000.0)
        self.assertEqual(inventarios.leer("a"), (1000.0, 2, [{"id": 1, "título": "ñ"}]))
        inventarios.guardar("a", 3, None, ahora=2000.0)   # el vendedor ya no se guarda
        self.assertEqual(inventarios.leer("a"), (2000.0, 3, None))
        self.assertEqual(inventarios.fecha("a"), 2000.0)
        self.assertIsNone(inventarios.fecha("b"))


class PruebasInventarioDeDiscogs(Base):
    def test_lo_recortado_da_las_mismas_ofertas_que_el_articulo_entero(self):
        completo = self.vendedor._ofertas([ARTICULO], "Low", "Secret Name")
        recortado = self.vendedor._ofertas([discogs._recortar(ARTICULO)], "Low", "Secret Name")
        self.assertEqual(len(completo), 1)
        self.assertEqual(completo, recortado)
        self.assertNotIn("comments", discogs._recortar(ARTICULO))

    def test_con_copia_reciente_no_se_pide_nada_a_discogs(self):
        inventarios.guardar("prueba", 1, [discogs._recortar(ARTICULO)])
        with mock.patch.object(self.vendedor, "_get", side_effect=AssertionError("no debe pedir nada")):
            ofertas = self.vendedor.buscar("Low", "Secret Name")
        self.assertEqual([o["producto_id"] for o in ofertas], ["11"])

    def test_copia_demasiado_antigua_se_ignora_y_se_busca_en_directo(self):
        hace_27_horas = time.time() - 27 * 3600
        inventarios.guardar("prueba", 1, [discogs._recortar(ARTICULO)], ahora=hace_27_horas)
        vacio = {"listings": [], "pagination": {"items": 0}}
        with mock.patch.object(self.vendedor, "_get", return_value=vacio) as get:
            self.assertEqual(self.vendedor.buscar("Low", "Secret Name"), [])
        self.assertTrue(get.called)

    def test_vendedor_pequeño_se_descarga_y_se_guarda_solo_con_cd(self):
        vinilo = {**ARTICULO, "id": 12, "release": {**ARTICULO["release"], "format": "Vinyl, LP"}}
        with mock.patch.object(self.vendedor, "_tamano", return_value=250), \
                mock.patch.object(self.vendedor, "_descargar", return_value=([ARTICULO, vinilo], 3)):
            self.assertEqual(self.vendedor.refrescar_inventario(), 1)
        self.assertEqual([a["id"] for a in inventarios.leer("prueba")[2]], [11])
        self.assertFalse(self.vendedor.inventario_vencido())

    def test_vendedor_grande_no_se_guarda(self):
        with mock.patch.object(self.vendedor, "_tamano", return_value=5100), \
                mock.patch.object(self.vendedor, "_descargar", side_effect=AssertionError("no se descarga")):
            self.assertIsNone(self.vendedor.refrescar_inventario())
        self.assertEqual(inventarios.leer("prueba")[2], None)

    def test_vendedor_sin_cd_no_se_salta_se_sigue_buscando_en_directo(self):
        with mock.patch.object(self.vendedor, "_tamano", return_value=0):
            self.assertIsNone(self.vendedor.refrescar_inventario())
        self.assertIsNone(inventarios.leer("prueba")[2])   # apuntado, pero sin copia
        vacio = {"listings": [], "pagination": {"items": 0, "pages": 1}}
        with mock.patch.object(self.vendedor, "_get", return_value=vacio) as get:
            self.vendedor.buscar("Low", "Secret Name")
        self.assertTrue(get.called)   # por si ha vuelto a tener CD

    def test_al_descargar_el_inventario_en_una_actualizacion_tambien_se_guarda(self):
        with mock.patch.object(self.vendedor, "_descargar", return_value=([ARTICULO], 2)):
            self.vendedor._inventario()
        self.assertEqual(len(inventarios.leer("prueba")[2]), 1)
        otro = discogs.TiendaDiscogs("Grande", "grande")
        with mock.patch.object(otro, "_descargar", return_value=([ARTICULO], 60)):
            otro._inventario()
        self.assertIsNone(inventarios.leer("grande"))


class Falsa:
    """Un vendedor de Discogs de mentira. conocida: ya tiene copia guardada; cacheable: al mirarlo, es pequeño."""

    def __init__(self, nombre, vencida=True, conocida=True, cacheable=True, falla=False):
        self.NOMBRE, self.vencida, self.conocida, self.cacheable, self.falla = nombre, vencida, conocida, cacheable, falla
        self.refrescada, self.vistas = False, []

    def inventario_vencido(self):
        return self.vencida

    def tiene_inventario(self):
        return self.conocida

    def clasificar_inventario(self):
        return self.cacheable

    def refrescar_inventario(self, forzar_tamano=True):
        if self.falla:
            raise RuntimeError("sin red")
        self.refrescada = True
        return 7 if self.cacheable else None


class PruebasRefrescoDeInventarios(Base):
    def setUp(self):
        super().setUp()
        self.act = web.Actualizador()
        patcher = mock.patch.object(web.Actualizador, "_arrancar")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_se_comprueban_los_desconocidos_y_se_descargan_los_conocidos(self):
        a, b, c, d, e, f = (Falsa("A"), Falsa("B", vencida=False), Falsa("C", conocida=False), Falsa("D"),
                            Falsa("E", conocida=False), Falsa("F"))
        con = db.conectar()
        db.apagar_tiendas(con, ["D"])
        con.close()
        with mock.patch.object(web, "TIENDAS", [a, b, c, d, e, f]):
            self.assertEqual(self.act.pedir_refresco(), 4)   # B no ha caducado y D está apagada
            self.assertEqual(self.act.pedir_refresco(), 0)   # ya están en cola: sin repetir
        trabajos = [(j.fase, [t.NOMBRE for t in j.tiendas]) for j in self.act._cola]
        self.assertEqual(trabajos, [("comprobar", ["C", "E"]), ("descargar", ["A"]), ("descargar", ["F"])])
        lote = self.act._cola[0].lote
        self.assertEqual((lote.a_comprobar, lote.a_descargar), (2, 2))

    def test_un_disco_pasa_por_delante_y_actualizar_todo_no_los_quita(self):
        with mock.patch.object(web, "TIENDAS", [Falsa("A"), Falsa("B", conocida=False)]):
            self.act.pedir_refresco()
        self.act.pedir(7, nuevo=True)
        self.act.pedir(None)
        tipos = [type(j).__name__ for j in self.act._cola]
        self.assertEqual(tipos, ["int", "Refresco", "Refresco", "NoneType"])

    def test_los_inventarios_no_cuentan_como_en_cola(self):
        with mock.patch.object(web, "TIENDAS", [Falsa("A"), Falsa("B"), Falsa("C")]):
            self.act.pedir_refresco()
        self.assertEqual(self.act.estado()["pendientes"], 0)
        self.act.pedir(None)
        self.assertEqual(self.act.estado()["pendientes"], 1)   # la actualización que espera detrás

    def test_el_n_de_m_solo_cuenta_los_vendedores_que_se_guardan(self):
        guardada, nueva, vacia = Falsa("Guardada"), Falsa("Nueva", conocida=False), Falsa("Vacía", conocida=False, cacheable=False)
        vistos = []
        for t in (guardada, nueva, vacia):
            original = t.refrescar_inventario
            t.refrescar_inventario = lambda forzar_tamano=True, t=t, original=original: (
                vistos.append((t.NOMBRE, self.act.estado()["inventarios"], self.act.estado()["hechos"], self.act.estado()["total"]))
                or original(forzar_tamano))
        with mock.patch.object(web, "TIENDAS", [guardada, nueva, vacia]), self.assertLogs("cdtracker", level="INFO") as registrado:
            self.act.pedir_refresco()
            self.act._trabajar()
        # Se comprobaron 2 (Nueva y Vacía): solo Nueva es pequeña, así que se descargan 2 (Guardada y Nueva), no 3
        self.assertEqual(vistos, [("Guardada", "descargar", 0, 2), ("Nueva", "descargar", 1, 2)])
        final = [l for l in registrado.output if "Inventarios de Discogs renovados" in l]
        self.assertEqual(len(final), 1)
        self.assertIn("2 guardados, 1 sin guardar", final[0])
        self.assertRegex(final[0], r"renovados en \d")

    def test_el_trabajador_renueva_y_cuenta_los_errores(self):
        buena, mala = Falsa("Buena"), Falsa("Mala", falla=True)
        lote = web.LoteRefresco(0, 2)
        self.act._cola = [web.Refresco([buena], lote), web.Refresco([mala], lote)]
        with self.assertLogs("cdtracker", level="INFO"):
            self.act._trabajar()
        self.assertTrue(buena.refrescada)
        self.assertEqual(self.act.estado()["errores"], ["Inventario de Mala: sin red"])
        self.assertFalse(self.act.estado()["en_curso"])


class PruebasHora(unittest.TestCase):
    def test_hora_antes(self):
        self.assertEqual([web.hora_antes(h, 30) for h in ("00:00", "09:00", "00:10", "23:45")],
                         ["23:30", "08:30", "23:40", "23:15"])


if __name__ == "__main__":
    unittest.main()
