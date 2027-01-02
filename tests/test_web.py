import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import db
import musicbrainz
import web

UUID = "11111111-2222-3333-4444-555555555555"
UUID2 = "66666666-7777-8888-9999-000000000000"
LOW = {"mbid": UUID, "nombre": "Low", "aclaracion": "Duluth slowcore", "pais": "US",
       "anios": "1993–2022", "puntuacion": 100}
OTRO = {"mbid": UUID2, "nombre": "Low", "aclaracion": "banda belga", "pais": "BE",
        "anios": "1980–1985", "puntuacion": 100}
DISCOS = [
    {"mbid": "rg1", "titulo": "Things We Lost in the Fire", "anio": 2001, "clase": "album"},
    {"mbid": "rg2", "titulo": "Secret Name", "anio": 1999, "clase": "album"},
    {"mbid": "rg3", "titulo": "Songs for a Dead Pilot", "anio": 2004, "clase": "ep"},
]


class RedirectNo(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class PruebasWeb(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        original = db.DB_PATH
        db.DB_PATH = Path(carpeta.name) / "prueba.db"
        self.addCleanup(setattr, db, "DB_PATH", original)
        self.con = db.conectar()
        self.addCleanup(self.con.close)
        self.pedidos = []
        self.buscar = self.parchear("buscar_artistas", return_value=[LOW])
        self.parchear("candidato_claro", side_effect=lambda c: c[0] if len(c) == 1 else None)
        self.parchear("artista", return_value={k: LOW[k] for k in LOW if k != "puntuacion"})
        self.parchear("discografia", return_value=DISCOS)
        p = mock.patch.object(web.actualizador, "pedir",
                              side_effect=lambda i=None, nuevo=False: self.pedidos.append((i, nuevo)))
        p.start()
        self.addCleanup(p.stop)

    def parchear(self, nombre, **kw):
        p = mock.patch.object(musicbrainz, nombre, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def post(self, ruta, datos):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        hilo = threading.Thread(target=srv.serve_forever, daemon=True)
        hilo.start()

        def parar():
            srv.shutdown()
            srv.server_close()
            hilo.join()
        self.addCleanup(parar)
        cuerpo = urllib.parse.urlencode(datos, doseq=True).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{ruta}", cuerpo)
        opener = urllib.request.build_opener(RedirectNo)
        try:
            opener.open(req)
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, e.headers.get("Location")
        self.fail("se esperaba una redirección")

    def test_conexion_cortada_no_es_error(self):
        # Si el navegador corta la conexión (p. ej. se pulsa otra vez mientras
        # MusicBrainz responde), no debe salir un error en la terminal.
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.handle_error = mock.Mock()
        hilo = threading.Thread(target=srv.serve_forever, daemon=True)
        hilo.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), hilo.join()))
        with mock.patch.object(web.Handler, "_html", side_effect=ConnectionAbortedError):
            with self.assertRaises(Exception):
                urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/artista?q=Low", timeout=5)
        srv.handle_error.assert_not_called()

    def test_titulo_de_la_lista_enlaza_al_proyecto(self):
        self.assertIn("href='https://github.com/calltheranger/cd-tracker'", web.pagina(self.con))

    def test_pagina_artista_tiene_volver(self):
        for h in (web.pagina_artista(self.con, q="Low"), web.pagina_artista(self.con, mbid="no-vale")):
            self.assertIn("<a href='/'>← Volver a mi lista</a>", h)

    def test_buscadores_con_nombres_distintos(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        h = web.pagina(self.con)
        self.assertIn("Buscar la discografía de un artista en MusicBrainz", h)
        self.assertIn("Filtrar mi lista por artista", h)
        self.assertNotIn("placeholder='Buscar artista…'", h)

    def test_discografia_plegada_detras_del_formulario_de_anadir(self):
        h = web.pagina(self.con)
        # Una sola tarjeta: «Añadir» a mano primero; la búsqueda de discografías
        # queda plegada en un desplegable a su lado, con su nota de para qué sirve.
        detalles = h[h.index("<details class='discografia'>"):]
        self.assertLess(h.index("action='/anadir'"), h.index("<details class='discografia'>"))
        self.assertIn("<summary title='Buscar la discografía de un artista en MusicBrainz'>Discografía</summary>", detalles)
        self.assertIn("placeholder='Nombre del artista…'", detalles)
        self.assertIn("Ver discografía", detalles)

    def test_varios_candidatos_muestra_lista(self):
        self.buscar.return_value = [LOW, OTRO]
        h = web.pagina_artista(self.con, q="Low")
        for t in ("Duluth slowcore", "banda belga", f"/artista?id={UUID}", f"/artista?id={UUID2}"):
            self.assertIn(t, h)
        self.assertNotIn("Secret Name", h)

    def test_elegir_muestra_lista_aunque_haya_uno_claro(self):
        h = web.pagina_artista(self.con, q="Low", elegir=True)
        self.assertIn(f"/artista?id={UUID}", h)
        self.assertNotIn("Secret Name", h)

    def test_candidato_claro_muestra_discografia(self):
        h = web.pagina_artista(self.con, q="Low")
        self.assertIn("Things We Lost in the Fire", h)
        self.assertIn("Secret Name", h)
        self.assertNotIn("Songs for a Dead Pilot", h)
        h = web.pagina_artista(self.con, mbid=UUID, ver={"ep"})
        self.assertIn("Songs for a Dead Pilot", h)

    def test_escapa_html(self):
        self.parchear("discografia", return_value=[
            {"mbid": "rgx", "titulo": '<b>Hola</b> & "más"', "anio": None, "clase": "album"}])
        h = web.pagina_artista(self.con, mbid=UUID)
        self.assertIn("&lt;b&gt;", h)
        self.assertNotIn("<b>Hola", h)

    def test_ya_lo_sigues(self):
        db.anadir_disco(self.con, "LOW", "things we lost in the fire")
        h = web.pagina_artista(self.con, mbid=UUID)
        self.assertIn("ya lo sigues", h)
        self.assertNotIn("value='rg1'", h)
        self.assertIn("value='rg2'", h)

    def test_musicbrainz_caido(self):
        self.buscar.side_effect = musicbrainz.ErrorMusicBrainz("x")
        self.assertIn("MusicBrainz no responde", web.pagina_artista(self.con, q="Low"))

    def test_sin_candidatos(self):
        self.buscar.return_value = []
        h = web.pagina_artista(self.con, q="zzz")
        self.assertIn("No he encontrado a ese artista", h)

    def test_seguir_anade_y_encola(self):
        codigo, destino = self.post("/seguir", {
            "artista": "Low", "rg": ["rg1", "rg2"], "titulo_rg1": "Things We Lost in the Fire",
            "anio_rg1": "2001", "titulo_rg2": "Secret Name", "anio_rg2": ""})
        self.assertEqual(codigo, 303)
        self.assertTrue(destino.startswith("/?msg="))
        filas = self.con.execute("SELECT id, mbid, anio FROM discos ORDER BY mbid").fetchall()
        self.assertEqual([(f["mbid"], f["anio"]) for f in filas], [("rg1", 2001), ("rg2", None)])
        self.assertEqual(self.pedidos, [(tuple(f["id"] for f in filas), True)])

    def test_boton_de_subir_al_final_de_la_pagina(self):
        self.assertIn("class='icono subir'", web.pagina(self.con))

    def test_la_pagina_muestra_el_temporizador_mientras_busca(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        act = web.Actualizador()
        act._estado.update(en_curso=True, inicio=web.time.time() - 125)
        with mock.patch.object(web, "actualizador", act):
            self.assertIn("id='progreso-tiempo'", web.pagina(self.con))
        self.assertNotIn("id='progreso-tiempo'", web.pagina(self.con))

    def test_lineas_de_progreso_segun_el_trabajo(self):
        """La barra parte el texto en dos líneas: arriba lo que se busca y debajo,
        en pequeño, la tienda, la cuenta y la cola (el reloj va aparte)."""
        base = {"rastreando": False, "hechos": 0, "total": 0, "actual": None,
                "tienda_actual": None, "inventarios": False, "solo_tiendas": None, "pendientes": 0}

        def lineas(**cambios):
            return web.lineas_progreso({**base, **cambios})

        # Todos los discos, uno a uno
        self.assertEqual(lineas(actual="Low – Secret Name", hechos=12, total=45),
                         ("Actualizando Low – Secret Name…", "12 de 45"))
        # Un disco nuevo, tienda a tienda: la tienda baja a la línea pequeña, con la cuenta y la cola
        self.assertEqual(lineas(rastreando=True, actual="Low – Secret Name", tienda_actual="Tapiman",
                                hechos=3, total=108, pendientes=2),
                         ("Buscando Low – Secret Name…", "Tapiman · 3 de 108 · y 2 más en cola"))
        # Inventarios de Discogs: el vendedor (o los de la tanda) acompaña a la cuenta
        self.assertEqual(lineas(inventarios="comprobar", solo_tiendas="Discogs · A Fie Bre",
                                hechos=1, total=54),
                         ("Comprobando el tamaño de los vendedores de Discogs…", "Discogs · A Fie Bre · 1 de 54"))
        self.assertEqual(lineas(inventarios="descargar", solo_tiendas="Discogs · RLazaro Discos",
                                hechos=4, total=12),
                         ("Renovando los inventarios de Discogs…", "Discogs · RLazaro Discos · 4 de 12"))
        # Tiendas recién añadidas: arriba las tiendas, debajo el disco que va tocando
        self.assertEqual(lineas(solo_tiendas="Tapiman, Bebsi", actual="Talk Talk – Spirit of Eden",
                                hechos=5, total=108),
                         ("Buscando en tiendas nuevas (Tapiman, Bebsi)…", "Talk Talk – Spirit of Eden · 5 de 108"))
        # Sin datos todavía: solo la acción, y la línea pequeña queda vacía (ahí solo el reloj)
        self.assertEqual(lineas(rastreando=True), ("Buscando…", ""))
        self.assertEqual(lineas(), ("Actualizando…", ""))

    def test_la_barra_nace_puesta_en_dos_lineas(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        act = web.Actualizador()
        act._cola += [["Bebsi"], ["Revólver"]]   # dos trabajos esperando: «y 2 más en cola»
        with mock.patch.object(web.time, "time", return_value=1_000_000.0), \
                mock.patch.object(web, "actualizador", act):
            act._estado.update(en_curso=True, inicio=1_000_000.0 - 125, hechos=3, total=108,
                               actual="Low – Secret Name", tienda_actual="Tapiman", rastreando=True)
            h = web.pagina(self.con)
        self.assertIn("Buscando Low – Secret Name…", h)
        self.assertIn("Tapiman · 3 de 108 · y 2 más en cola", h)
        self.assertIn("id='progreso-detalle'", h)
        self.assertIn("⏱ 2:05", h)   # el reloj, en la línea pequeña (transcurrido = 125 s exactos)

    def test_la_lista_vacia_explica_que_hacer_y_ofrece_ejemplos(self):
        vacia = web.pagina(self.con)
        self.assertIn("Sigue tu primer disco", vacia)
        self.assertIn(f"en {len(web.TIENDAS)} tiendas", vacia)
        self.assertIn("data-artista='Television' data-titulo='Marquee Moon'", vacia)
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        self.assertNotIn("Sigue tu primer disco", web.pagina(self.con))
        db.apartar_sin_resultados(self.con, i)   # sigue uno, aunque no se haya encontrado
        apartado = web.pagina(self.con)
        self.assertNotIn("Sigue tu primer disco", apartado)
        self.assertIn("Están abajo, en «Discos sin resultado»", apartado)

    def test_los_textos_apagados_se_leen(self):
        """Contraste de 4,5:1 o más (WCAG AA) de los grises sobre los fondos en los que van."""
        def luz(color):
            c = color.lstrip("#")
            c = "".join(x * 2 for x in c) if len(c) == 3 else c
            r, g, b = ((v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4)
                       for v in (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))
            return .2126 * r + .7152 * g + .0722 * b
        claro = web.CSS[web.CSS.index(":root{"):web.CSS.index("@media")]
        for tema in (claro, web.OSCURO, web.RETRO):
            color = dict(re.findall(r"--([\w-]+):(#[0-9a-f]+)", tema))
            for texto in ("muted", "off", "bad", "accent"):
                for fondo in ("bg", "card"):
                    a, b = sorted((luz(color[texto]), luz(color[fondo])), reverse=True)
                    self.assertGreaterEqual((a + .05) / (b + .05), 4.5, (texto, fondo, color[texto]))

    def test_la_hoja_de_tiendas_explica_la_marca_de_discogs(self):
        with mock.patch.object(web, "CLAVE_DE", {"Tapiman": "tapiman", "Disco 100": "disco-100"}):
            self.assertIn("vendedor de Discogs</span>", web.panel_tiendas(set()))
        with mock.patch.object(web, "CLAVE_DE", {"Disco 100": "disco-100"}):   # sin token no hay vendedores
            self.assertNotIn("vendedor de Discogs</span>", web.panel_tiendas(set()))

    def test_filtrar_por_tienda_ensena_solo_esa_y_no_la_lista_de_tiendas(self):
        a = db.anadir_disco(self.con, "Low", "Secret Name")
        b = db.anadir_disco(self.con, "Talk Talk", "Spirit of Eden")
        for disco, tienda in ((a, "Disco 100"), (a, "Tremolo"), (b, "Tremolo")):
            db.guardar_oferta(self.con, disco, {"tienda": tienda, "producto_id": str(disco), "nombre": "x", "url": "u",
                                                "formato": "CD", "sello": None, "precio": 1000, "en_stock": True})
        self.con.commit()
        self.assertNotIn("<div class='solo-tienda'>", web.pagina(self.con))
        html = web.pagina(self.con, prefs={**web.leer_preferencias(""), "tienda": web.CLAVE_DE["Disco 100"]})
        self.assertIn("Solo <b>Disco 100</b> · 1 disco</span><a href='/?tienda=todas' ", html)
        self.assertEqual(re.findall(r"<section id='(d\d+)'", html), [f"d{a}"])
        fuera_de_la_hoja = re.sub(r"<details class='buscar-en'>.*?</details>", "", html, flags=re.S)
        self.assertNotIn("Revólver", fuera_de_la_hoja)   # antes salían todas las tiendas, una tras otra
        self.assertNotIn(f"/?tienda={web.CLAVE_DE['Tremolo']}'", fuera_de_la_hoja)

    def test_la_cuenta_de_cada_tienda_lleva_a_sus_discos(self):
        with mock.patch.object(web, "CLAVE_DE", {"Disco 100": "disco-100", "Tremolo": "tremolo"}):
            html = web.panel_tiendas(set(), {"Disco 100": 5}, 10)
        self.assertRegex(html, r"<a class='cuenta hay' href='/\?tienda=disco-100'[^>]*>5/10</a>")
        self.assertRegex(html, r"<span class='cuenta'[^>]*>0/10</span>")   # sin discos no hay a dónde ir

    def test_solo_anadir_va_relleno(self):
        vacia = web.pagina(self.con)
        self.assertNotIn(">Actualizar</button>", vacia)   # sin discos no hay nada que actualizar
        db.anadir_disco(self.con, "Low", "Secret Name")
        act = web.Actualizador()
        with mock.patch.object(web, "actualizador", act):
            quieta = web.pagina(self.con)
            act._estado.update(en_curso=True, inicio=web.time.time())
            buscando = web.pagina(self.con)
        self.assertIn("<button class='actualizar' aria-label='Actualizar'><span>Actualizar</span>", quieta)
        self.assertIn("<button class='parar' ", buscando)
        for html in (vacia, quieta, buscando):
            fuera_de_la_hoja = re.sub(r"<details class='buscar-en'>.*?</details>", "", html, flags=re.S)
            self.assertEqual(re.findall(r"<button class='primario[^>]*>([^<]*)", fuera_de_la_hoja), ["Añadir"])

    def test_la_barra_se_queda_fija_al_recorrer_la_lista(self):
        # position:sticky pegada arriba, por debajo del fondo de la hoja de tiendas (z-index 4)
        self.assertIn(".progreso{position:sticky;top:0;z-index:3", web.ESTILO)

    def test_disco_agotado_en_todas_las_tiendas_va_en_rojo(self):
        agotado = db.anadir_disco(self.con, "Low", "Secret Name")
        con_stock = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        for disco, tienda, stock in ((agotado, "Tapiman", False), (agotado, "Bebsi", False),
                                     (con_stock, "Tapiman", False), (con_stock, "Bebsi", True)):
            db.guardar_oferta(self.con, disco, {"tienda": tienda, "producto_id": "1", "nombre": "x", "url": "u",
                                                "formato": "CD", "sello": None, "precio": 1000, "en_stock": stock})
        self.con.commit()
        html = web.pagina(self.con, prefs={**web.leer_preferencias(""), "agotados": "1"})
        self.assertIn(f"<section id='d{agotado}' class='disco sin-stock'", html)
        self.assertIn(f"<section id='d{con_stock}' class='disco'", html)

    def test_boton_de_tema_y_estilos_de_los_dos_temas(self):
        html = web.pagina(self.con)
        self.assertIn("id='tema'", html)
        self.assertIn(":root[data-tema=oscuro]{color-scheme:dark;--bg:#141416", html)
        self.assertIn(":root:not([data-tema=claro]){color-scheme:dark;--bg:#141416", html)
        self.assertNotIn("@@", html)

    def test_la_pegatina_es_solo_para_los_discos_con_precio(self):
        for titulo, en_stock in (("Barato", True), ("Agotado", False)):
            i = db.anadir_disco(self.con, "Low", titulo)
            db.guardar_oferta(self.con, i, {"tienda": "Tapiman", "producto_id": titulo, "nombre": titulo, "url": "https://t.es",
                                            "formato": "CD", "sello": None, "precio": 950, "en_stock": en_stock})
        self.con.commit()
        html = web.pagina(self.con, prefs={**web.leer_preferencias(""), "agotados": "1"})
        self.assertEqual(html.count("<div class='p pegatina'>"), 1)
        self.assertEqual(html.count("<div class='p'>"), 1)

    def test_el_tema_retro_lleva_todos_los_colores_y_sus_fuentes(self):
        def nombres(tema):
            return set(re.findall(r"--([\w-]+):", tema))
        self.assertEqual(nombres(web.RETRO), nombres(web.OSCURO))   # si falta uno, sale el del claro o el oscuro
        self.assertIn(f":root[data-tema=retro]{{{web.RETRO}}}", web.CSS)
        for ruta in re.findall(r"url\((/fuentes/[^)]+)\)", web.CSS):
            archivo, tipo = web.ICONOS[ruta]
            self.assertEqual(tipo, "font/woff2")
            self.assertEqual(archivo.read_bytes()[:4], b"wOF2")

    def test_conmutador_de_vista_detallada_y_compacta(self):
        # Dos iconos en lugar del «Contraer ›»: se ven las dos opciones y cuál está puesta
        html = web.pagina(self.con)
        self.assertNotIn("id='ver-detalle'", html)   # sin discos no hay barra
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("id='ver-detalle'", html)
        self.assertIn("id='ver-compacto'", html)
        self.assertIn("aria-pressed='true'", html)
        self.assertIn("aria-pressed='false'", html)
        self.assertIn("window.fijarVista", html)
        self.assertNotIn("id='contraer'", html)
        self.assertIn("html.contraido .disco:not(.abierto) table", html)

    def test_cada_disco_con_tiendas_tiene_boton_para_abrirlas(self):
        con_ofertas = db.anadir_disco(self.con, "Low", "Secret Name")
        db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")  # sin buscar: no hay tiendas
        db.guardar_oferta(self.con, con_ofertas, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                                  "formato": "CD", "sello": None, "precio": 1000, "en_stock": True})
        self.con.commit()
        html = web.pagina(self.con)
        self.assertEqual(html.count("class='link exp'"), 1)
        self.assertIn("html.contraido .disco:not(.abierto) table", html)

    def _ofertas(self, disco, n, en_stock=True):
        for i in range(n):
            db.guardar_oferta(self.con, disco, {"tienda": "Tapiman", "producto_id": f"{disco}-{en_stock}-{i}",
                                                "nombre": f"edición {i} {en_stock}", "url": "u", "formato": "CD", "sello": None,
                                                "precio": 1000 + i, "en_stock": en_stock})
        self.con.commit()

    def test_en_el_movil_cada_oferta_va_en_dos_lineas(self):
        # Antes la tabla no cabía y el precio quedaba fuera de la tarjeta
        self._ofertas(db.anadir_disco(self.con, "Low", "Secret Name"), 1)
        html = web.pagina(self.con)
        self.assertIn("<tr class='cabecera'><th>Tienda</th><th>Edición</th><th class='num'>Precio</th>", html)
        self.assertNotIn("<th>Formato</th>", html)
        self.assertIn("grid-template-areas:'tienda precio quitar' 'edicion edicion quitar'", html)
        self.assertNotIn("min-width:560px", html)

    def test_se_ven_cinco_ofertas_y_el_resto_con_ver_mas(self):
        self._ofertas(db.anadir_disco(self.con, "Low", "Secret Name"), 8)
        html = web.pagina(self.con)
        filas = re.findall(r"<tr class='([^']*)'[^>]*><td class='t'>", html)
        self.assertEqual(["extra" in f for f in filas], [False] * 5 + [True] * 3)
        self.assertIn("ganadora", filas[0])   # la mejor oferta siempre está a la vista
        self.assertRegex(html, r"class='mas' data-n='3'[^>]*>Ver 3 más<svg")

    def test_con_cinco_ofertas_no_hay_ver_mas(self):
        self._ofertas(db.anadir_disco(self.con, "Low", "Secret Name"), 5)
        html = web.pagina(self.con)
        self.assertNotIn("<button type='button' class='mas'", html)
        self.assertNotRegex(html, r"<tr class='[^']*extra")

    def test_las_agotadas_son_las_que_quedan_detras_de_ver_mas(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        self._ofertas(i, 1, en_stock=False)
        self._ofertas(i, 5)
        html = web.pagina(self.con, prefs={**web.leer_preferencias(""), "agotados": "1"})
        filas = re.findall(r"<tr class='([^']*)'[^>]*><td class='t'>", html)
        self.assertEqual(filas[-1], "agotado extra")

    def test_no_se_muestra_el_numero_de_mostrados(self):
        con_ofertas = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, con_ofertas, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                                  "formato": "CD", "sello": None, "precio": 1000, "en_stock": True})
        agotado = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")  # oculto: está agotado
        db.guardar_oferta(self.con, agotado, {"tienda": "Tapiman", "producto_id": "2", "nombre": "x", "url": "u",
                                              "formato": "CD", "sello": None, "precio": 1000, "en_stock": False})
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("Discos <span class='badge'>2</span>", html)   # la cuenta, discreta, junto a los chips
        self.assertNotIn("en seguimiento", html)
        self.assertNotIn("· 1 mostrado", html)
        self.assertRegex(html, r"id='ver-detalle'[^>]*aria-pressed='true'")   # la detallada, marcada de inicio

    def test_cada_tienda_enseña_cuantos_discos_tiene_de_los_que_sigues(self):
        def oferta(disco, tienda, stock=True, producto="1"):
            db.guardar_oferta(self.con, disco, {"tienda": tienda, "producto_id": producto, "nombre": "x", "url": "u",
                                                "formato": "CD", "sello": None, "precio": 1000, "en_stock": stock})
        a = db.anadir_disco(self.con, "Low", "Secret Name")
        b = db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        c = db.anadir_disco(self.con, "Black Uhuru", "Sinsemilla")
        db.apartar_sin_resultados(self.con, db.anadir_disco(self.con, "Nadie", "Nada"))   # no cuenta en el total
        oferta(a, "Disco 100"); oferta(a, "Disco 100", producto="2")   # dos ediciones del mismo disco: cuenta 1
        oferta(b, "Disco 100"); oferta(c, "Disco 100", stock=False)    # agotado: no cuenta
        oferta(a, "Tremolo")
        self.con.commit()
        self.assertEqual(web.encontrados_por_tienda(web.datos(self.con)), {"Disco 100": 2, "Tremolo": 1})
        html = web.pagina(self.con)

        def cuenta(tienda):
            clave = web.CLAVE_DE[tienda]
            return re.search(rf"value='{clave}'.*?<(?:a|span) class='cuenta[^']*'[^>]*>(\d+/\d+)</(?:a|span)>", html, re.S).group(1)
        self.assertEqual([cuenta("Disco 100"), cuenta("Tremolo"), cuenta("Rotor Discos")], ["2/3", "1/3", "0/3"])

    def test_la_mejor_oferta_con_stock_va_marcada_en_su_fila(self):
        def oferta(precio, tienda, stock=True):
            db.guardar_oferta(self.con, d, {"tienda": tienda, "producto_id": "1", "nombre": "x", "url": "u",
                                            "formato": "CD", "sello": None, "precio": precio, "en_stock": stock})
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        oferta(1245, "Tapiman")                        # con stock, cara
        oferta(850, "Revolver")                        # con stock, barata: la ganadora
        oferta(500, "Tremolo", stock=False)            # más barata aún, pero agotada: no cuenta
        self.con.commit()
        html = web.pagina(self.con)
        self.assertEqual(html.count("class='ganadora'"), 1)
        self.assertIn("title='La oferta más barata con stock ahora mismo'", html)   # el motivo, al pasar el ratón
        inicio = html.index("class='ganadora'")
        self.assertIn("8,50", html[inicio:html.index("</tr>", inicio)])   # la marcada es la barata, no la cara

    def test_con_una_sola_edicion_no_se_marca_ninguna(self):
        d = db.anadir_disco(self.con, "Talk Talk", "Spirit of Eden")
        db.guardar_oferta(self.con, d, {"tienda": "Revolver", "producto_id": "1", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 2495, "en_stock": True})
        self.con.commit()
        html = web.pagina(self.con)
        self.assertNotIn("class='ganadora'", html)   # con una sola fila no hay nada que comparar

    def test_con_agotados_a_la_vista_la_ganadora_es_la_mas_barata_con_stock(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, d, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 850, "en_stock": False})
        db.guardar_oferta(self.con, d, {"tienda": "Revolver", "producto_id": "2", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 1245, "en_stock": True})
        self.con.commit()
        html = web.pagina(self.con, prefs=web.leer_preferencias("agotados=1"))
        self.assertEqual(html.count("class='ganadora'"), 1)
        inicio = html.index("class='ganadora'")
        self.assertIn("12,45", html[inicio:html.index("</tr>", inicio)])   # la agotada más barata no se marca

    def test_el_precio_grande_lleva_a_la_oferta_para_comprar(self):
        def oferta(precio, tienda, stock=True):
            db.guardar_oferta(self.con, d, {"tienda": tienda, "producto_id": "1", "nombre": "x", "url": f"https://tienda/{tienda}",
                                            "formato": "CD", "sello": None, "precio": precio, "en_stock": stock})
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        oferta(1245, "Tapiman")
        oferta(850, "Revolver")                        # la ganadora: la más barata con stock
        oferta(500, "Tremolo", stock=False)            # más barata aún, pero agotada
        self.con.commit()
        html = web.pagina(self.con)
        # el precio grande de la cabecera lleva a la oferta ganadora, como la Edición de su fila
        esperado = ("<a class='comprar' href='https://tienda/Revolver' target='_blank' rel='noopener' "
                    "title='Comprar esta edición en Revolver'>8,50<span class='eur'> €</span></a>")
        self.assertIn(esperado, html)
        self.assertNotIn("href='https://tienda/Tremolo'", html)   # la agotada no se puede comprar
        self.assertNotIn("href='https://tienda/Tapiman' target='_blank' rel='noopener' title='Comprar", html)  # ni la cara

    def test_sin_stock_el_precio_grande_no_enlaza(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, d, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 850, "en_stock": False})
        self.con.commit()
        # con los agotados ocultos el disco no se ve ni él; hay que enseñarlos para ver la cabecera
        html = web.pagina(self.con, prefs=web.leer_preferencias("agotados=1"))
        self.assertIn("<div class='p'>—</div>", html)
        self.assertNotIn("class='comprar'", html)      # sin oferta con stock, no hay a dónde ir

    def test_la_portada_enlaza_a_discogs(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        # la búsqueda de Discogs con el artista y el título, en CD (& escapado en el atributo)
        esperado = ("<a class='enlace-portada' href='https://www.discogs.com/search/?q=Low%20Secret%20Name"
                    "&amp;type=release&amp;format=CD' target='_blank' rel='noopener' "
                    "title='Ver este disco en Discogs' aria-label='Ver este disco en Discogs'>")
        self.assertIn(esperado + "<div class='portada vacia", html)
        self.assertIn(">L</div></a>", html)            # la inicial sigue dentro del enlace

    def test_la_portada_con_imagen_tambien_enlaza(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        self.con.commit()
        ruta = db.ruta_portada(d)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(b"jpg")
        html = web.pagina(self.con)
        esperado = ("<a class='enlace-portada' href='https://www.discogs.com/search/?q=Low%20Secret%20Name"
                    "&amp;type=release&amp;format=CD' target='_blank' rel='noopener' "
                    "title='Ver este disco en Discogs' aria-label='Ver este disco en Discogs'>")
        self.assertIn(esperado + "<img class='portada'", html)

    def test_la_portada_lleva_al_mercado_del_master(self):
        d = db.anadir_disco(self.con, "Angine de Poitrine", "Vol.II")
        db.guardar_master(self.con, d, 4183758)
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("href='https://www.discogs.com/shop/list?master=4183758"
                      "&amp;sort=price&amp;sortOrder=ascending&amp;formatName=CD' "
                      "target='_blank' rel='noopener' "
                      "title='Copias en CD a la venta en Discogs' aria-label='Copias en CD a la venta en Discogs'",
                      html)

    def test_la_portada_lleva_al_mercado_de_la_edicion_sin_master(self):
        # el ejemplo del usuario: «Elliott – Photorecording» no tiene master;
        # su mercado en Discogs es el de la edición (sell/release/1097379)
        d = db.anadir_disco(self.con, "Elliott", "Photorecording")
        db.guardar_release(self.con, d, 1097379)
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("href='https://www.discogs.com/sell/release/1097379' "
                      "target='_blank' rel='noopener' "
                      "title='Copias a la venta en Discogs' aria-label='Copias a la venta en Discogs'",
                      html)
        self.assertNotIn("shop/list?master=", html)   # nada de master: no lo tiene

    def test_resolver_discogs_guarda_master_o_edicion(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        otro = db.anadir_disco(self.con, "Elliott", "Photorecording")
        tercero = db.anadir_disco(self.con, "Angine de Poitrine", "Vol.II")
        self.con.commit()
        hallazgos = {"Secret Name": (4183758, None),          # con master: se guarda el master
                     "Photorecording": (None, 1097379),       # sin master: se guarda la edición
                     "Vol.II": (None, None)}                  # sin nada claro: otra vuelta
        with mock.patch.object(web._discogs, "hay_token", return_value=True), \
             mock.patch.object(web._discogs, "buscar_discogs",
                               side_effect=lambda a, t: hallazgos[t]):
            nuevos = web.resolver_discogs(self.con)
        self.assertEqual(nuevos, 2)
        self.assertEqual(self.con.execute("SELECT id_master FROM discos WHERE id=?", (d,)).fetchone()[0], 4183758)
        self.assertEqual(self.con.execute("SELECT id_release FROM discos WHERE id=?", (otro,)).fetchone()[0], 1097379)
        # sin coincidencia clara se queda sin nada: se volverá a intentar en otra vuelta
        fila = self.con.execute("SELECT id_master, id_release FROM discos WHERE id=?", (tercero,)).fetchone()
        self.assertIsNone(fila["id_master"])
        self.assertIsNone(fila["id_release"])

    def test_resuelto_no_se_vuelve_a_buscar(self):
        # con el master o la edición guardados, la vuelta siguiente ni los mira
        con_edicion = db.anadir_disco(self.con, "Elliott", "Photorecording")
        db.guardar_release(self.con, con_edicion, 1097379)
        con_master = db.anadir_disco(self.con, "Angine de Poitrine", "Vol.II")
        db.guardar_master(self.con, con_master, 4183758)
        db.anadir_disco(self.con, "Low", "Secret Name")   # solo este tiene algo que buscar
        self.con.commit()
        with mock.patch.object(web._discogs, "hay_token", return_value=True), \
             mock.patch.object(web._discogs, "buscar_discogs", return_value=(None, None)) as buscar:
            web.resolver_discogs(self.con)
        buscar.assert_called_once()   # solo por el disco que le faltaba el enlace
        self.assertEqual(buscar.call_args.args, ("Low", "Secret Name"))

    def test_buscar_enlaces_no_bloquea_la_base_mientras_espera_a_discogs(self):
        # La lectura de los discos quedaba abierta durante las peticiones, y una actualización
        # en marcha no podía guardar: «database is locked», y se quedaba a medias.
        import sqlite3
        for titulo in ("Secret Name", "Trust", "Hey What"):
            db.anadir_disco(self.con, "Low", titulo)
        self.con.commit()

        def mientras_tanto(artista, titulo):
            otra = sqlite3.connect(db.DB_PATH, timeout=0.2)   # la actualización, guardando
            try:
                otra.execute("UPDATE discos SET ultima_busqueda='hoy'")
                otra.commit()
            finally:
                otra.close()
            return 1, None
        with mock.patch.object(web._discogs, "hay_token", return_value=True), \
             mock.patch.object(web._discogs, "buscar_discogs", side_effect=mientras_tanto):
            self.assertEqual(web.resolver_discogs(self.con), 3)

    def test_sin_token_no_se_buscan_enlaces(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        self.con.commit()
        with mock.patch.object(web._discogs, "hay_token", return_value=False), \
             mock.patch.object(web._discogs, "buscar_discogs", side_effect=AssertionError("no debe pedirse nada")):
            self.assertEqual(web.resolver_discogs(self.con), 0)

    def test_la_portada_vacia_muestra_la_inicial_con_un_tono_propio(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn(">L</div>", html)                    # la inicial del artista, no la nota musical
        self.assertNotIn("♪", html)
        tono = re.search(r"portada vacia (p\d)", html).group(1)
        self.assertIn(f".portada.vacia.{tono}", web.CSS)   # el tono existe en la hoja de estilos
        self.assertEqual(tono, web.tono_portada("low"))    # determinista (da igual mayúsculas y acentos)
        self.assertEqual(web.pagina(self.con).count(f"portada vacia {tono}"), 1)   # y estable entre páginas

    def test_el_precio_lleva_el_euro_aparte_en_la_cabecera_y_en_la_tabla(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, d, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 1990, "en_stock": True})
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("<div class='p pegatina'><a class='comprar' href='u' target='_blank' rel='noopener' "
                      "title='Comprar esta edición en Tapiman'>19,90<span class='eur'> €</span></a></div>", html)   # el precio grande, ahora con su enlace
        self.assertIn("<td class='num'>19,90<span class='eur'> €</span></td>", html)   # y las filas
        self.assertNotIn("19,90 €", html)                  # el € pegado a la cifra ya no se usa aquí
        self.assertIn(".eur{font-size:.75em", web.CSS)

    def test_la_cabecera_precio_se_alinea_con_las_cifras(self):
        # La columna va a la derecha (td.num); la cabecera th.num también, o "PRECIO"
        # queda pegado a la izquierda de su columna mientras las cifras van a la derecha
        self.assertIn("th.num{text-align:right}", web.CSS)

    def test_el_bloque_de_cambios_lleva_borde_de_acento(self):
        # La lista de cambios es un aviso, no un formulario: se distingue al primer vistazo
        self.assertIn(".cambios{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent)", web.CSS)

    def test_el_registro_y_la_ultima_actualizacion_en_la_fila_de_utilidades(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertNotIn("class='pie'", html)   # el pie como párrafo propio ya no existe
        fila = html.index("class='abajo'")
        self.assertLess(fila, html.index("class='actualizacion'"))
        self.assertIn("Actualizado: </span>nunca</span>", html)
        self.assertLess(html.index("class='actualizacion'"), html.index("class='icono subir'"))
        self.assertNotIn("href='/registro'", html)   # ahora es un botón de la cabecera

    def test_el_pie_dice_cuanto_hace_y_la_hora_exacta_en_el_tooltip(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        ult = (datetime.now() - timedelta(hours=3, minutes=5)).isoformat(timespec="seconds")
        self.con.execute("UPDATE discos SET ultima_busqueda=? WHERE id=?", (ult, i))
        self.con.commit()
        self.assertIn(f"Actualizado: </span><time datetime='{ult}'>3 h</time>", web.pagina(self.con))
        self.assertIn(f"title='Actualizado hace 3 h ({ult.replace('T', ' ')})'", web.pagina(self.con))

    def test_el_tiempo_del_pie_va_abreviado(self):
        ahora = datetime(2027, 1, 2, 12, 0)
        casos = {timedelta(seconds=5): "ahora", timedelta(minutes=12): "12 min", timedelta(hours=18): "18 h",
                 timedelta(days=1): "1 día", timedelta(days=45): "+1 mes"}
        for hace, texto in casos.items():
            self.assertEqual(web.hace_corto((ahora - hace).isoformat(), ahora), texto)

    def test_las_busquedas_sin_resultado_comparten_fila_con_las_utilidades(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        self.assertIn("<div class='abajo'><div class='utiles'>", web.pagina(self.con))   # sin ninguna, solo la fila
        db.apartar_sin_resultados(self.con, i)
        html = web.pagina(self.con)
        # Primero la lista y, justo detrás, la fila: el CSS (.sin-res + .utiles) la sube a su lado
        self.assertIn("<div class='abajo'><details class='sin-res' id='sin-resultados'>", html)
        self.assertIn("</details><div class='utiles'>", html)

    def test_el_boton_actualizar_no_lleva_la_hora(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        self.con.execute("UPDATE discos SET ultima_busqueda=? WHERE id=?",
                         ((datetime.now() - timedelta(hours=3)).isoformat(timespec="seconds"), i))
        self.con.commit()
        html = web.pagina(self.con)
        # el botón dice solo «Actualizar»; la frescura se cuenta al pasar el ratón
        self.assertRegex(html, r"<button class='actualizar' aria-label='Actualizar' "
                               r"title='Última actualización: hace 3 h \([^']*\)'><span>Actualizar</span>")
        self.assertNotIn("class='cuando'", html)        # nada de tiempo dentro del botón
        self.assertEqual(html.count("hace 3 h"), 2)     # solo en el tooltip y en el pie

    def test_sin_busquedas_el_boton_no_lleva_frescura(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("<button class='actualizar' aria-label='Actualizar'><span>Actualizar</span>", html)
        self.assertNotIn("class='cuando'", html)        # la clase ya no existe en ninguna parte
        self.assertIn("Actualizado: </span>nunca</span>", html)   # el pie sí dice la verdad

    def test_exportar_es_un_icono_con_etiqueta_para_lectores(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("aria-label='Exportar en CSV'", html)
        self.assertNotIn(">Exportar</button>", html)
        self.assertIn("<svg viewBox='0 0 24 24'", html)
        self.assertLess(html.index("action='/exportar'"), html.index("action='/registro'"))
        self.assertLess(html.index("action='/registro'"), html.index("action='/actualizar'"))

    def test_enlace_a_busquedas_sin_resultado(self):
        db.anadir_disco(self.con, "Low", "Things We Lost in the Fire")
        self.assertNotIn("href='#sin-resultados'", web.pagina(self.con))
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        db.apartar_sin_resultados(self.con, i)
        html = web.pagina(self.con)
        self.assertIn("href='#sin-resultados'", html)
        self.assertRegex(html, r"class='chip-f' href='#sin-resultados'[^>]*>"
                                r"<span class='t-larga'>Sin resultado</span>"
                                r"<span class='t-corta'>Sin res\.</span> "
                                r"<span class='badge'>1</span><span class='flecha'>")
        self.assertIn(".chip-f .t-corta{display:none}", html)
        self.assertIn(".chip-f .t-corta{display:inline}", html)   # en ≤400 px la etiqueta se acorta
        self.assertIn("<details class='sin-res' id='sin-resultados'>", html)

    def test_el_nombre_del_disco_sin_resultado_enlaza_a_discogs(self):
        # sin master guardado (todavía, o porque Discogs no lo tiene): la búsqueda del álbum en CD
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        db.apartar_sin_resultados(self.con, i)
        self.con.commit()
        html = web.pagina(self.con)
        esperado = ("<a class='album' href='https://www.discogs.com/search/?q=Low%20Secret%20Name"
                    "&amp;type=release&amp;format=CD' target='_blank' rel='noopener' "
                    "title='Ver este disco en Discogs' aria-label='Ver este disco en Discogs'>")
        self.assertIn(f"{esperado}<span class='art'>Low</span> "
                      "<span class='tit'>– Secret Name</span></a>", html)
        self.assertNotIn("class='comprar'", html)   # sin ofertas, no hay precio que sea enlace

    def test_el_disco_sin_resultado_con_master_lleva_al_mercado(self):
        i = db.anadir_disco(self.con, "Angine de Poitrine", "Vol.II")
        db.guardar_master(self.con, i, 4183758)     # el fondo lo averiguó antes de apartarlo
        db.apartar_sin_resultados(self.con, i)
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("href='https://www.discogs.com/shop/list?master=4183758"
                      "&amp;sort=price&amp;sortOrder=ascending&amp;formatName=CD' "
                      "target='_blank' rel='noopener' "
                      "title='Copias en CD a la venta en Discogs' aria-label='Copias en CD a la venta en Discogs'",
                      html)

    def test_el_disco_sin_resultado_con_edicion_lleva_a_su_mercado(self):
        # el ejemplo del usuario: «Elliott – Photorecording» no tiene master,
        # su mercado es el de la edición (sell/release/1097379)
        i = db.anadir_disco(self.con, "Elliott", "Photorecording")
        db.guardar_release(self.con, i, 1097379)
        db.apartar_sin_resultados(self.con, i)
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("href='https://www.discogs.com/sell/release/1097379' "
                      "target='_blank' rel='noopener' "
                      "title='Copias a la venta en Discogs' aria-label='Copias a la venta en Discogs'",
                      html)

    def test_el_orden_es_un_control_segmentado(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("role='group' aria-label='Orden de la lista'", html)
        self.assertIn("<span class='activo' aria-current='true'>Artista</span>", html)
        self.assertIn("href='/?orden=barato'>Más barato</a>", html)
        self.assertIn("href='/?orden=caro'>Más caro</a>", html)
        self.assertNotIn("Ordenar:", html)   # la etiqueta sobra: el control se explica solo

    def test_los_agotados_son_un_chip_que_se_enciende(self):
        d = db.anadir_disco(self.con, "Low", "Secret Name")
        db.guardar_oferta(self.con, d, {"tienda": "Tapiman", "producto_id": "1", "nombre": "x", "url": "u",
                                        "formato": "CD", "sello": None, "precio": 1000, "en_stock": False})
        self.con.commit()
        html = web.pagina(self.con)
        self.assertIn("class='chip-f' href='/?agotados=1'", html)   # apagado: chip que enciende
        self.assertIn(">Agotados <span class='badge'>1</span></a>", html)
        self.assertNotIn("Mostrar agotados", html)
        encendido = web.pagina(self.con, prefs={**web.leer_preferencias(""), "agotados": "1"})
        self.assertIn("class='chip-f encendida' href='/?agotados=0'", encendido)
        self.assertNotIn("Ocultar agotados", encendido)

    def test_sin_agotados_el_chip_muestra_un_cero_quieto(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("class='chip-f apagada'", html)
        self.assertIn(">Agotados <span class='badge'>0</span></span>", html)

    def test_el_selector_de_tiendas_es_un_boton_con_cuenta(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("<summary class='boton-tiendas'", html)
        self.assertIn("<span class='txt'>Tiendas</span>", html)
        self.assertRegex(html, r"class='cuenta-tiendas'>\d+")
        self.assertNotIn("Buscar en ", html)   # el texto largo, ahora en el tooltip
        self.assertIn("title='Elegir en qué tiendas buscar", html)

    def test_el_buscador_lleva_lupa(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        html = web.pagina(self.con)
        self.assertIn("<div class='caja'><span class='lupa'>", html)
        self.assertIn(".buscar .caja .lupa{position:absolute", html)
        self.assertIn("padding:6px 30px 6px 31px", html)   # sitio para la lupa a la izquierda

    def test_seguir_recupera_sin_resultados(self):
        i = db.anadir_disco(self.con, "Low", "Secret Name")
        db.apartar_sin_resultados(self.con, i)
        self.post("/seguir", {"artista": "Low", "rg": "rg2", "titulo_rg2": "Secret Name", "anio_rg2": "1999"})
        fila = self.con.execute("SELECT sin_resultados FROM discos WHERE id=?", (i,)).fetchone()
        self.assertIsNone(fila["sin_resultados"])

    def test_enlaces_de_candidatos_llevan_q(self):
        self.buscar.return_value = [LOW, OTRO]
        h = web.pagina_artista(self.con, q="Low")
        self.assertIn(f"/artista?id={UUID}&amp;q=Low", h)
        self.assertIn(f"/artista?id={UUID2}&amp;q=Low", h)

    def test_otro_artista_lleva_elegir_y_q(self):
        h = web.pagina_artista(self.con, mbid=UUID, q="Lowe")
        self.assertIn("/artista?q=Lowe&amp;elegir=1", h)

    def test_otro_artista_sin_q_usa_el_nombre(self):
        h = web.pagina_artista(self.con, mbid=UUID)
        self.assertIn("/artista?q=Low&amp;elegir=1", h)

    def test_candidato_claro_no_vuelve_a_pedir_el_artista(self):
        art = self.parchear("artista", return_value={})
        h = web.pagina_artista(self.con, q="Low")
        art.assert_not_called()
        self.assertIn("Duluth slowcore", h)
        self.assertIn("Secret Name", h)

    def test_id_invalido_no_llama_a_musicbrainz(self):
        h = web.pagina_artista(self.con, mbid="<script>")
        self.assertIn("No he encontrado a ese artista", h)
        self.assertNotIn("no responde", h)
        self.assertEqual(h.count("<script>"), 1)  # solo el del tema: el id recibido no se cuela en la página
        self.assertFalse(web.musicbrainz.artista.called)
        self.assertFalse(web.musicbrainz.discografia.called)

    def test_artista_404(self):
        self.parchear("artista", side_effect=musicbrainz.ErrorMusicBrainz("x", codigo=404))
        h = web.pagina_artista(self.con, mbid=UUID)
        self.assertIn("No he encontrado a ese artista", h)
        self.assertNotIn("no responde", h)

    def test_discografia_truncada_avisa(self):
        lista = musicbrainz.ListaDiscos(DISCOS)
        lista.truncada = True
        self.parchear("discografia", return_value=lista)
        self.assertIn("Solo se muestran los primeros 500 discos.", web.pagina_artista(self.con, mbid=UUID))
        self.parchear("discografia", return_value=musicbrainz.ListaDiscos(DISCOS))
        self.assertNotIn("primeros 500", web.pagina_artista(self.con, mbid=UUID))

    def test_seguir_reutiliza_disco_escrito_a_mano(self):
        i = db.anadir_disco(self.con, "LOW", "things we lost in the fire")
        db.apartar_sin_resultados(self.con, i)
        self.post("/seguir", {"artista": "Low", "rg": "rg1", "titulo_rg1": "Things We Lost in the Fire",
                              "anio_rg1": "2001"})
        filas = self.con.execute("SELECT * FROM discos").fetchall()
        self.assertEqual(len(filas), 1)
        self.assertEqual((filas[0]["id"], filas[0]["mbid"], filas[0]["anio"]), (i, "rg1", 2001))
        self.assertIsNone(filas[0]["sin_resultados"])
        self.assertEqual(self.pedidos, [((i,), True)])

    def test_seguir_anio_unicode_no_rompe(self):
        codigo, _ = self.post("/seguir", {"artista": "Low", "rg": "rg2", "titulo_rg2": "Secret Name",
                                          "anio_rg2": "²"})
        self.assertEqual(codigo, 303)
        self.assertIsNone(self.con.execute("SELECT anio FROM discos").fetchone()["anio"])

    def test_seguir_deduplica_rg(self):
        codigo, destino = self.post("/seguir", {"artista": "Low", "rg": ["rg2", "rg2"],
                                                "titulo_rg2": "Secret Name", "anio_rg2": "1999"})
        self.assertIn("Siguiendo%201%20disco", destino)
        self.assertEqual(len(self.pedidos[0][0]), 1)

    def test_todas_las_cajas_tienen_boton_limpiar(self):
        db.anadir_disco(self.con, "Low", "Secret Name")
        h = web.pagina(self.con)
        cajas = h.split("<div class='caja'>")[1:]
        self.assertGreaterEqual(len(cajas), 4)
        for c in cajas:
            self.assertIn("class='limpiar'", c.split("</div>")[0])

    def test_seguir_sin_marcar(self):
        codigo, destino = self.post("/seguir", {"artista": "Low"})
        self.assertEqual((codigo, destino), (303, "/"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM discos").fetchone()[0], 0)
        self.assertEqual(self.pedidos, [])


class PruebasMarcaDiscogs(unittest.TestCase):
    def test_marca_solo_en_vendedores_de_discogs(self):
        self.assertIn("class='origen'", web.enlace_tienda("Tapiman"))
        self.assertNotIn("class='origen'", web.enlace_tienda("Disco 100"))

    def test_panel_lista_plana_con_un_solo_par_todas_ninguna(self):
        claves = {"Disco 100": "disco-100", "Tapiman": "tapiman", "Bebsi": "bebsi"}
        with mock.patch.object(web, "CLAVE_DE", claves):
            html = web.panel_tiendas(set())
        self.assertEqual(html.count("name='tienda'"), 3)   # las casillas de las tiendas
        self.assertNotIn("grupo", html)           # se acabaron los grupos fijos
        self.assertNotIn("Marcar todas", html)    # y el control duplicado de antes
        self.assertIn("class='link b-todas'", html)
        self.assertIn("class='link b-ninguna'", html)
        self.assertIn("Guardar", html)

    def test_panel_marca_los_vendedores_de_discogs_con_el_iconito(self):
        claves = {"Disco 100": "disco-100", "Tapiman": "tapiman"}
        with mock.patch.object(web, "CLAVE_DE", claves):
            html = web.panel_tiendas(set())
        self.assertEqual(html.count("class='origen'"), 1)   # Tapiman lleva el ◉; Disco 100, no


class PruebasHojaTiendas(unittest.TestCase):
    """La hoja lateral de tiendas: lo que se sirve (el script del navegador filtra,
    ordena y marca sobre data-nombre y data-hits, y solo toca las filas visibles)."""

    def panel(self, claves, apagadas=frozenset(), encontrados=None, total=0):
        with mock.patch.object(web, "CLAVE_DE", claves):
            return web.panel_tiendas(set(apagadas), encontrados, total)

    def test_la_hoja_trae_buscador_orden_filtro_y_cierre(self):
        html = self.panel({"Tapiman": "tapiman"})
        self.assertIn("aria-label='Buscar tienda'", html)
        self.assertIn("data-orden='hits'", html)
        self.assertIn("data-orden='nombre'", html)
        self.assertIn("Solo con resultados", html)
        self.assertIn("class='cerrar'", html)
        self.assertIn("class='cuantas'", html)

    def test_cada_fila_lleva_nombre_y_aciertos_para_el_script(self):
        claves = {"Tapiman": "tapiman", "Revólver": "revolver"}
        html = self.panel(claves, encontrados={"Tapiman": 2}, total=6)
        self.assertIn("data-nombre='tapiman'", html)
        self.assertIn("data-hits='2'", html)
        self.assertIn("2/6", html)
        self.assertIn("data-hits='0'", html)

    def test_el_orden_inicial_es_resultados_y_luego_nombre(self):
        claves = {"Bravo": "bravo", "Alfa": "alfa", "Charlie": "charlie"}
        html = self.panel(claves, encontrados={"Bravo": 1, "Alfa": 2}, total=2)
        self.assertLess(html.index("value='alfa'"), html.index("value='bravo'"))    # 2/2 primero
        self.assertLess(html.index("value='bravo'"), html.index("value='charlie'")) # 1/2, y sin ofertas al final

    def test_las_tiendas_apagadas_salen_sin_marcar_y_sin_cuenta(self):
        claves = {"Tapiman": "tapiman", "Bebsi": "bebsi"}
        html = self.panel(claves, apagadas={"Bebsi"}, encontrados={"Bebsi": 3}, total=6)
        self.assertIn("value='bebsi'>", html)             # sin «checked»
        self.assertIn("value='tapiman' checked>", html)
        self.assertNotIn("3/6", html)                     # su cuenta ya no significa nada
        self.assertIn(">1/2</span>", html)                # la píldora de la cabecera: 1 marcada de 2


class PruebasEtiquetasDeFormato(unittest.TestCase):
    def test_un_cd_normal_no_lleva_etiqueta(self):
        for formato in ("CD", "cd", "CD, Album, RE, RM", "", None):
            self.assertEqual(web.etiquetas_formato(formato), [], formato)

    def test_solo_sale_lo_que_se_aparta_de_un_cd(self):
        for formato, etiquetas in (
                ("2xCD", ["2xCD"]),
                ("2xCD, Album, Dlx · VG+", ["2xCD", "VG+"]),
                ("CD, Album, Enh, RE · NM or M-", ["NM or M-"]),
                ("CD, Album, Promo", ["Promo"]),
                ("CDr, Album", ["CDr"]),
                ("CD (2ª mano)", ["2ª mano"]),
                ("CD (2ª mano: VG+)", ["2ª mano: VG+"]),
                ("CD (disco M, funda M)", ["disco M, funda M"]),   # antes salía «CD (disco M»
                ("CD (preventa)", ["preventa"]),
                ("3xCD + DVD + Box · NM or M-", ["3xCD + DVD + Box", "NM or M-"])):
            self.assertEqual(web.etiquetas_formato(formato), etiquetas, formato)

    def test_el_formato_completo_y_el_sello_van_en_el_tooltip(self):
        o = {"formato": "CD, Album · M", "sello": "Epic <x>", "url": "u", "nombre": "n", "en_stock": True}
        celda = web.celda_edicion(o)
        self.assertIn("title='CD, Album · M · Epic &lt;x&gt;'", celda)
        self.assertIn("<span class='fmt'>M</span>", celda)
        self.assertNotIn("title=", web.celda_edicion({**o, "formato": None, "sello": None}))


class PruebasColaDeActualizaciones(unittest.TestCase):
    def setUp(self):
        self.act = web.Actualizador()
        patcher = mock.patch.object(web.Actualizador, "_arrancar")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tiendas_nuevas_van_en_tandas(self):
        tiendas = [mock.Mock(NOMBRE=f"T{i}") for i in range(7)]
        self.act.pedir_tiendas(tiendas)
        self.assertEqual([len(t) for t in self.act._cola], [3, 3, 1])

    def test_disco_nuevo_pasa_por_delante_de_las_tiendas_nuevas(self):
        self.act.pedir_tiendas([mock.Mock(NOMBRE=f"T{i}") for i in range(5)])
        self.act.pedir(7, nuevo=True)
        self.act.pedir(8, nuevo=True)
        self.assertEqual(self.act._cola[:2], [7, 8])
        self.assertTrue(all(isinstance(t, list) for t in self.act._cola[2:]))

    def test_actualizar_todo_sustituye_a_las_tandas_pendientes(self):
        self.act.pedir_tiendas([mock.Mock(NOMBRE=f"T{i}") for i in range(5)])
        self.act.pedir(None)
        self.assertEqual(self.act._cola, [None])


class PruebasTemporizador(unittest.TestCase):
    def test_formato_del_tiempo(self):
        self.assertEqual([web.tiempo_txt(s) for s in (0, 12, 135, 3599, 3725)],
                         ["0:00", "0:12", "2:15", "59:59", "1:02:05"])

    def test_estado_da_los_segundos_solo_si_esta_buscando(self):
        act = web.Actualizador()
        self.assertIsNone(act.estado()["transcurrido"])
        act._estado.update(en_curso=True, inicio=web.time.time() - 125)
        self.assertGreaterEqual(act.estado()["transcurrido"], 125)


class PruebasHaceTxt(unittest.TestCase):
    AHORA = datetime(2026, 12, 27, 12, 0, 0)

    def test_granularidad_de_la_frescura(self):
        casos = [(None, ""), ("", ""),
                 ("2026-12-27T12:00:30", "ahora mismo"),
                 ("2026-12-27T11:40:00", "hace 20 min"),
                 ("2026-12-27T09:00:00", "hace 3 h"),
                 ("2026-12-26T12:00:00", "hace 1 día"),
                 ("2026-12-25T12:00:00", "hace 2 días"),
                 ("2026-11-20T12:00:00", "hace más de un mes")]
        for ult, esperado in casos:
            self.assertEqual(web.hace_txt(ult, ahora=self.AHORA), esperado, msg=repr(ult))

    def test_un_reloj_atrasado_da_ahora_mismo_y_no_un_error(self):
        futuro = (self.AHORA + timedelta(minutes=5)).isoformat(timespec="seconds")
        self.assertEqual(web.hace_txt(futuro, ahora=self.AHORA), "ahora mismo")


if __name__ == "__main__":
    unittest.main()
