"""El mensaje diario por Telegram, contra un servidor de mentira que hace de API de bots."""

import json
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import db
import telegram
import web

TOKEN = "123456:AAEsecreto_de-prueba"


def hace(horas):
    return (datetime.now() - timedelta(hours=horas)).isoformat(timespec="seconds")


class ApiFalsa(BaseHTTPRequestHandler):
    def do_POST(self):
        s = self.server
        datos = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        metodo = self.path.rsplit("/", 1)[1]
        s.recibido.append((metodo, datos))
        codigo, cuerpo = 200, {"ok": True, "result": {}}
        if not self.path.startswith(f"/bot{TOKEN}/"):
            codigo, cuerpo = 401, {"ok": False, "description": "Unauthorized"}
        elif metodo == "getMe":
            cuerpo["result"] = {"username": "mi_cd_bot"}
        elif metodo == "getUpdates":
            cuerpo["result"] = s.updates
        elif s.fallos:
            codigo, cuerpo = s.fallos.pop(0)
        b = json.dumps(cuerpo).encode()
        self.send_response(codigo)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


def arrancar(prueba, servidor):
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    prueba.addCleanup(servidor.server_close)
    prueba.addCleanup(servidor.shutdown)
    return f"http://127.0.0.1:{servidor.server_address[1]}"


class PruebasTelegram(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), ApiFalsa)
        self.api.recibido, self.api.updates, self.api.fallos = [], [], []
        parche = mock.patch.object(telegram, "API", arrancar(self, self.api))
        parche.start()
        self.addCleanup(parche.stop)

    def poner_token(self, texto=TOKEN + "\n"):
        telegram.ruta_token().write_text(texto, encoding="utf-8")

    def enlazar(self, hasta=None):
        self.poner_token()
        self.api.updates = [self.llega(f"/start {telegram.codigo()}")]
        self.assertEqual(telegram.enlazar(self.con, hasta or hace(24)), "Dan")

    @staticmethod
    def llega(texto, tipo="private", chat=77):
        return {"update_id": 1, "message": {"text": texto, "chat": {"id": chat, "type": tipo, "first_name": "Dan"}}}

    def disco(self, titulo, antes, ahora, tienda="Tapiman", url="https://t.es/?a=1&b=2"):
        """antes y ahora: céntimos, None (agotado) o «no» (la edición no existía)."""
        i = db.anadir_disco(self.con, "Low & Co", titulo)
        self.con.execute("UPDATE discos SET creado=? WHERE id=?", (hace(72), i))
        oid = self.con.execute("INSERT INTO ofertas(disco_id, tienda, producto_id, nombre, url, visto) VALUES (?,?,?,?,?,?)",
                               (i, tienda, titulo, "x", url, hace(1))).lastrowid
        for horas, p in ((48, antes), (1, ahora)):
            if p != "no":
                self.con.execute("INSERT INTO precios VALUES (?,?,?,?)", (oid, hace(horas), p or 1000, int(p is not None)))
        self.con.commit()

    def enviados(self):
        return [d for m, d in self.api.recibido if m == "sendMessage"]

    def test_solo_se_enlaza_el_chat_que_manda_el_codigo(self):
        self.poner_token()
        codigo = telegram.codigo()
        self.api.updates = [self.llega("/start"), self.llega("hola", chat=5), self.llega(f"/start {codigo}", tipo="group", chat=-9)]
        self.assertIsNone(telegram.enlazar(self.con, hace(1)))
        self.assertIsNone(telegram.enlazado(self.con))
        self.api.updates.insert(0, self.llega(f"/start {codigo}"))
        self.assertEqual(telegram.enlazar(self.con, hace(1)), "Dan")
        self.assertEqual(telegram.enlazado(self.con)["chat"], "77")
        self.poner_token("999:otro")     # otro bot: el chat hay que volver a enlazarlo
        self.assertIsNone(telegram.enlazado(self.con))

    def test_el_mensaje_lleva_todos_los_cambios_con_su_enlace(self):
        self.disco("Barato", 1200, 850)
        self.disco("Caro", 1000, 1100)
        self.disco("Agotado", 900, None)
        self.disco("Vuelve", None, 700)
        self.disco("Nueva", "no", 1500)
        self.enlazar()
        web.mandar_cambios()
        [m] = self.enviados()
        self.assertEqual((m["chat_id"], m["parse_mode"]), ("77", "HTML"))
        t = m["text"]
        self.assertIn("1 disco más barato, 1 disco vuelve a tener stock, 1 disco se ha agotado, 1 disco más caro, 1 edición nueva.", t)
        self.assertIn('• <a href="https://t.es/?a=1&amp;b=2">Low &amp; Co – Barato</a>: de 12,00 € a 8,50 € en Tapiman', t)
        self.assertIn("Vuelve</a>: desde 7,00 € en Tapiman", t)
        self.assertIn("• <b>Low &amp; Co – Agotado</b> (costaba 9,00 €)", t)
        self.assertIn("Nueva</a>: 15,00 € en Tapiman", t)

    def test_cada_mensaje_cuenta_desde_el_anterior_y_sin_cambios_lo_dice(self):
        self.disco("Barato", 1200, 850)
        self.enlazar()
        web.mandar_cambios()
        web.mandar_cambios()
        primero, segundo = (m["text"] for m in self.enviados())
        self.assertIn("Barato", primero)
        self.assertNotIn("Barato", segundo)
        self.assertIn("Sin cambios.", segundo)

    def test_si_no_se_puede_enviar_los_cambios_van_en_el_siguiente(self):
        self.disco("Barato", 1200, 850)
        self.enlazar()
        self.api.fallos = [(403, {"description": "Forbidden: bot was blocked by the user"})]
        with self.assertLogs("cdtracker", level="WARNING") as registrado:
            web.mandar_cambios()
        self.assertIn("lo has bloqueado", registrado.output[0])
        self.assertNotIn(TOKEN, registrado.output[0])
        self.assertEqual(len(self.enviados()), 1)      # bloqueado: no se insiste
        web.mandar_cambios()
        self.assertIn("Barato", self.enviados()[-1]["text"])

    def test_si_telegram_falla_un_momento_se_insiste_sin_repetir_lo_enviado(self):
        self.poner_token()
        esperas = []
        self.api.fallos = [(200, {"result": {}}), (502, {}), (429, {"parameters": {"retry_after": 90}})]
        telegram.enviar("77", ["a" * 3000, "b" * 3000], dormir=esperas.append)
        self.assertEqual([m["text"][0] for m in self.enviados()], ["a", "b", "b", "b"])
        self.assertEqual(esperas, [1, 10, 90])

    def test_sin_red_el_error_no_lleva_el_token(self):
        self.poner_token()
        with mock.patch.object(telegram, "API", "http://127.0.0.1:1"), self.assertRaises(telegram.ErrorTelegram) as e:
            telegram.nombre_bot()
        self.assertNotIn(TOKEN, str(e.exception))

    def test_una_lista_larga_se_reparte_en_varios_mensajes(self):
        lineas = [f"• disco {i} " + "x" * 150 for i in range(100)]
        partes = telegram.trozos(lineas)
        self.assertGreater(len(partes), 3)
        self.assertTrue(all(len(p) <= telegram.MAX_TEXTO for p in partes))
        self.assertEqual("\n".join(partes).split("\n"), lineas)

    def test_de_noche_llega_sin_sonido(self):
        self.assertEqual([web.de_noche(datetime(2027, 1, 2, h, 59)) for h in (22, 23, 0, 8, 9)],
                         [False, True, True, True, False])

    def test_sin_configurar_no_hace_nada(self):
        with self.assertNoLogs("cdtracker"):
            web.mandar_cambios()
        self.assertEqual(self.api.recibido, [])

    def _trabajar(self, pedir, al_buscar=None):
        act = web.Actualizador()
        listo = threading.Event()

        def buscar(*a, **k):
            if al_buscar:
                al_buscar(act)
            return []

        with mock.patch.object(web, "actualizar", side_effect=buscar), \
                mock.patch.object(web, "mandar_cambios", side_effect=listo.set):
            pedir(act)
            act._hilo.join(10)
            return listo.wait(0.5)

    def test_solo_la_actualizacion_diaria_manda_el_mensaje(self):
        self.assertTrue(self._trabajar(lambda a: a.pedir_diaria()))
        self.assertFalse(self._trabajar(lambda a: a.pedir()))
        self.assertFalse(self._trabajar(lambda a: a.pedir(1)))
        self.assertFalse(self._trabajar(lambda a: a.pedir_diaria(), al_buscar=lambda a: a.parar()))

    def test_la_pagina_guia_de_principio_a_fin(self):
        base = arrancar(self, web.Servidor(("127.0.0.1", 0), web.Handler))

        def ver():
            return urllib.request.urlopen(base + "/telegram").read().decode()

        def pulsar(accion):
            datos = urllib.parse.urlencode({"accion": accion}).encode()
            return urllib.request.urlopen(base + "/telegram", datos).read().decode()

        self.assertIn("@BotFather", ver())
        self.poner_token("malo:token")
        self.assertIn("Telegram no acepta el token", ver())
        self.poner_token()
        html = ver()
        self.assertIn(f"https://t.me/mi_cd_bot?start={telegram.codigo()}", html)
        self.assertNotIn(TOKEN, html)
        self.assertIn("Aún no ha llegado tu código", pulsar("conectar"))
        self.api.updates = [self.llega(f"/start {telegram.codigo()}")]
        self.assertIn("✓ Conectado con <b>Dan</b>", pulsar("conectar"))
        antes = telegram.enlazado(self.con)["hasta"]
        self.assertIn("Prueba enviada", pulsar("prueba"))
        self.assertIn("Mensaje de prueba", self.enviados()[0]["text"])
        self.assertEqual(telegram.enlazado(self.con)["hasta"], antes)   # la prueba no cuenta como el diario
        self.assertIn("Desconectado", pulsar("desconectar"))
        self.assertIsNone(telegram.enlazado(self.con))


if __name__ == "__main__":
    unittest.main()
