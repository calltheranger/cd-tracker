"""Web local para ver y gestionar la lista de CDs.

Por defecto solo se puede abrir desde el propio ordenador (127.0.0.1). Con la
variable CDTRACKER_HOST=0.0.0.0 (p. ej. en un NAS, con Docker) se puede abrir
desde los demás equipos de la red. No tiene contraseña: no la expongas a internet."""
import csv
import io
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import zlib
from datetime import datetime, timedelta
from html import escape
from http.cookies import SimpleCookie
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import copias
import db
import musicbrainz
import portadas
import registro
import salud
import telegram
from cdtracker import actualizar, agrupar_errores, duracion_txt, tiendas_sin_buscar
from tiendas import CIUDADES, TIENDAS, WEBS, normalizar
from tiendas import discogs as _discogs

HOST = os.environ.get("CDTRACKER_HOST", "127.0.0.1")
PUERTO = int(os.environ.get("CDTRACKER_PUERTO", "8765"))
URL_PROYECTO = "https://github.com/calltheranger/cd-tracker"
RUTA_REGISTRO = db.DB_PATH.with_name("cdtracker.log")


TIENDAS_POR_COMPROBACION = 5   # vendedores de Discogs cuyo tamaño se mira de una vez (unos 6 segundos)
TIENDAS_POR_TANDA = 3   # tiendas nuevas que se buscan de una vez (ver Actualizador.pedir_tiendas)


class Refresco:
    """Trabajo en segundo plano con los inventarios de Discogs de una renovación (un LoteRefresco):
    fase «comprobar» (mirar cuántos CD tienen unos vendedores y decidir si se guardan) o
    «descargar» (bajar y guardar el inventario de uno). medido: su tamaño ya se acaba de mirar."""

    def __init__(self, tiendas, lote, fase="descargar", medido=False):
        self.tiendas, self.lote, self.fase, self.medido = tiendas, lote, fase, medido


class LoteRefresco:
    """Cuenta lo que lleva una renovación entera de inventarios: cuántos vendedores hay que comprobar y
    cuántos se guardan (esto se va sabiendo según se comprueban), y al acabar apunta cuánto ha tardado."""

    def __init__(self, a_comprobar=0, a_descargar=0):
        self.a_comprobar, self.a_descargar, self.inicio = a_comprobar, a_descargar, None
        self.comprobadas = self.descargadas = self.guardados = self.sin_guardar = self.fallos = 0

    def acabado(self):
        return self.comprobadas >= self.a_comprobar and self.descargadas >= self.a_descargar


def segundo_plano(trabajo):
    """Trabajos que se hacen detrás de los discos: tandas de tiendas nuevas e inventarios."""
    return isinstance(trabajo, (list, Refresco))


class Actualizador:
    """Hace las actualizaciones en segundo plano, una detrás de otra, para que
    la web responda al momento. Los trabajos son None (todos los discos), el
    id de un disco (al añadirlo o al pulsar ↻), una tupla de ids (varios discos:
    los que se vuelven a añadir desde «Discos sin resultado») o una lista de
    tiendas (todos los discos, pero solo en esas tiendas: las recién añadidas)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cola = []
        self._hilo = None
        self._parar = threading.Event()   # lo pide el botón «Parar» de la web
        self._avisar = False   # la actualización de todos que está en cola es la diaria: al acabar, mensaje
        self._nuevos = set()   # discos recién añadidos: se muestra «Buscando…»
        self._estado = {"en_curso": False, "hechos": 0, "total": 0, "actual": None,
                        "errores": [], "apartados": [], "terminado": None, "solo_tiendas": None,
                        "rastreando": False, "inicio": None, "inventarios": False, "tienda_actual": None}

    def pedir(self, disco_id=None, nuevo=False):
        """disco_id: un id, una tupla de ids o None (todos).
        nuevo: disco(s) recién añadido(s) (o devuelto(s) a la lista), no una actualización."""
        with self._lock:
            if nuevo and disco_id is not None:
                self._nuevos.update(disco_id if isinstance(disco_id, tuple) else (disco_id,))
            # Sin duplicados: si ya se van a actualizar todos, un disco suelto sobra.
            if disco_id not in self._cola and None not in self._cola:
                if disco_id is None:  # y la búsqueda en tiendas nuevas, también
                    self._cola = [t for t in self._cola if not isinstance(t, list)]
                    self._cola.append(disco_id)
                else:  # un disco suelto pasa por delante de lo que se hace en segundo plano
                    i = next((k for k, t in enumerate(self._cola) if segundo_plano(t)), len(self._cola))
                    self._cola.insert(i, disco_id)
            self._arrancar()

    def pedir_diaria(self):
        """La actualización diaria: la de todos los discos y, al acabar, el mensaje con los cambios."""
        with self._lock:
            self._avisar = True
        self.pedir()

    def pedir_tiendas(self, tiendas):
        with self._lock:
            if None not in self._cola:
                # En tandas pequeñas: cada una se da por buscada al acabar (si se reinicia
                # no se pierde todo) y un disco nuevo solo espera a que acabe la tanda en curso.
                tiendas = list(tiendas)
                self._cola += [tiendas[i:i + TIENDAS_POR_TANDA] for i in range(0, len(tiendas), TIENDAS_POR_TANDA)]
            self._arrancar()

    def parar(self):
        """Deja de buscar: lo que está en marcha se corta en la siguiente tienda o
        disco y lo que quede en cola se descarta. Devuelve True si había algo en marcha."""
        with self._lock:
            if not self._estado["en_curso"]:
                return False
            self._parar.set()
            self._cola = []
            self._avisar = False
            return True

    def pedir_refresco(self, forzar=False):
        """Renueva los inventarios guardados de los vendedores de Discogs. Sin forzar, solo los caducados.
        Primero se comprueba el tamaño de los que no se sabe si se guardan (en tandas pequeñas) y
        luego se descarga uno a uno el de los que sí, así el «N de M» solo cuenta los que se guardan.
        Un disco nuevo pasa por delante de todo esto. Devuelve cuántos vendedores se han puesto en cola."""
        con = db.conectar()
        try:
            apagadas = db.tiendas_apagadas(con)
        finally:
            con.close()
        candidatas = [t for t in TIENDAS if hasattr(t, "refrescar_inventario") and t.NOMBRE not in apagadas
                      and (forzar or t.inventario_vencido())]
        with self._lock:
            en_cola = {t.NOMBRE for j in self._cola if isinstance(j, Refresco) for t in j.tiendas}
            nuevas = [t for t in candidatas if t.NOMBRE not in en_cola]
            conocidas = [t for t in nuevas if t.tiene_inventario()]
            por_mirar = [t for t in nuevas if t not in conocidas]
            lote = LoteRefresco(len(por_mirar), len(conocidas))
            self._cola += [Refresco(por_mirar[i:i + TIENDAS_POR_COMPROBACION], lote, "comprobar")
                           for i in range(0, len(por_mirar), TIENDAS_POR_COMPROBACION)]
            self._cola += [Refresco([t], lote) for t in conocidas]
            if nuevas:
                self._arrancar()
        return len(nuevas)

    def _arrancar(self):
        """Pone en marcha el hilo si no está trabajando (con self._lock cogido).
        Lo pedido ahora anula cualquier «Parar» que se hubiera pedido."""
        self._parar.clear()
        if not (self._hilo and self._hilo.is_alive()):
            self._estado.update(en_curso=True, hechos=0, total=0, actual=None, errores=[], apartados=[],
                                inicio=time.time(), rastreando=self._es_nuevo(self._cola[0]) if self._cola else False)
            self._hilo = threading.Thread(target=self._trabajar, daemon=True)
            self._hilo.start()

    def _es_nuevo(self, trabajo):
        # Los trabajos de tiendas nuevas son listas (no se pueden buscar en un set)
        if isinstance(trabajo, tuple):
            return any(i in self._nuevos for i in trabajo)
        return not segundo_plano(trabajo) and trabajo in self._nuevos

    def estado(self):
        with self._lock:
            e = self._estado
            # Los inventarios van de uno en uno y no cuentan como «en cola»: ya tienen su «3 de 54»
            return {**e, "errores": agrupar_errores(e["errores"]),
                    "pendientes": sum(not isinstance(j, Refresco) for j in self._cola),
                    "parando": self._parar.is_set(),
                    # segundos que lleva buscando (desde que se puso en marcha, aunque se hayan ido añadiendo más)
                    "transcurrido": time.time() - e["inicio"] if e["en_curso"] and e["inicio"] else None}

    def _progreso(self, hechos, total, actual, tienda=None):
        with self._lock:
            self._estado.update(hechos=hechos, total=total, actual=actual, tienda_actual=tienda)

    @staticmethod
    def _resumen(texto):
        registro.log.info(texto)

    def _renovar_inventarios(self, refresco):
        errores, lote = [], refresco.lote
        if lote.inicio is None:
            lote.inicio = time.monotonic()
        for t in refresco.tiendas:
            if self._parar.is_set():   # parado por la web: se deja el resto de la tanda sin hacer
                break
            try:
                if refresco.fase == "comprobar":
                    if t.clasificar_inventario():   # pequeño: su inventario se guardará (se cuenta en el «N de M»)
                        with self._lock:
                            lote.a_descargar += 1
                            self._cola.append(Refresco([t], lote, medido=True))
                    else:
                        lote.sin_guardar += 1
                        registro.log.info("Inventario de %s: no se guarda (vacío o muy grande)", t.NOMBRE)
                else:
                    empezo = time.monotonic()
                    n = t.refrescar_inventario(forzar_tamano=not refresco.medido)
                    registro.log.info("Inventario de %s: %s", t.NOMBRE,
                                      f"{n} CD guardados en {duracion_txt(time.monotonic() - empezo)}" if n is not None
                                      else "no se guarda (vacío o muy grande)")
                    lote.guardados += n is not None
                    lote.sin_guardar += n is None
            except Exception as e:
                registro.log.exception("No se pudo renovar el inventario de %s", t.NOMBRE)
                errores.append(f"Inventario de {t.NOMBRE}: {e}")
                lote.fallos += 1
        if refresco.fase == "comprobar":
            lote.comprobadas += len(refresco.tiendas)
        else:
            lote.descargadas += len(refresco.tiendas)
        with self._lock:
            self._estado["hechos"] = lote.comprobadas if refresco.fase == "comprobar" else lote.descargadas
        if lote.acabado():
            registro.log.info("Inventarios de Discogs renovados en %s: %d guardados, %d sin guardar (vacíos o muy grandes), %d con error",
                              duracion_txt(time.monotonic() - lote.inicio), lote.guardados, lote.sin_guardar, lote.fallos)
        return errores

    @staticmethod
    def _registrar_fin(errores):
        for e in errores:
            registro.log.warning("%s", e)
        abiertos = registro.ficheros_abiertos()
        registro.log.info("Búsqueda terminada: %d error(es)%s", len(errores),
                          f". Ficheros abiertos: {abiertos[0]} de {abiertos[1]}" if abiertos else "")

    def _trabajar(self):
        while True:
            with self._lock:
                if not self._cola:
                    self._estado.update(en_curso=False, actual=None, terminado=db.ahora())
                    return
                trabajo = self._cola.pop(0)
                if self._parar.is_set():   # parado mientras esto estaba en cola: se descarta
                    continue
                avisar = trabajo is None and self._avisar
                if avisar:
                    self._avisar = False
                refresco = trabajo if isinstance(trabajo, Refresco) else None
                solo = trabajo if isinstance(trabajo, list) else (refresco.tiendas if refresco else None)
                self._estado["solo_tiendas"] = ", ".join(t.NOMBRE for t in solo) if solo else None
                self._estado["rastreando"] = self._es_nuevo(trabajo)
                self._estado["inventarios"] = refresco.fase if refresco else False
                if refresco:
                    lote = refresco.lote
                    hechos, total = ((lote.comprobadas, lote.a_comprobar) if refresco.fase == "comprobar"
                                     else (lote.descargadas, lote.a_descargar))
                    self._estado.update(hechos=hechos, total=total, actual=None)
                elif not solo:
                    self._nuevos.difference_update(trabajo if isinstance(trabajo, tuple) else (trabajo,))
            con = db.conectar()
            apartados = []
            try:
                if refresco:
                    errores = self._renovar_inventarios(refresco)
                elif solo:
                    registro.log.info("Buscando en tiendas nuevas: %s", ", ".join(t.NOMBRE for t in solo))
                    errores = actualizar(con, tiendas=solo, log=_registrar, progreso=self._progreso,
                                         parar=self._parar.is_set)
                else:
                    registro.log.info("Búsqueda de %s", "todos los discos" if trabajo is None else f"disco(s) {trabajo}")
                    errores = actualizar(con, solo_disco=trabajo, log=_registrar, progreso=self._progreso,
                                         apartados=apartados, resumen=self._resumen, parar=self._parar.is_set)
            except Exception as e:  # que un fallo inesperado no deje la cola colgada
                registro.log.exception("Error inesperado en la búsqueda")
                errores = [f"Error inesperado: {e}"]
            finally:
                con.close()
            self._registrar_fin(errores)
            with self._lock:
                self._estado["errores"] += errores
                self._estado["apartados"] += apartados
            if avisar and not self._parar.is_set():   # parada a medias: lo que falte se cuenta mañana
                threading.Thread(target=mandar_cambios, daemon=True).start()   # aparte: puede tener que insistir


actualizador = Actualizador()


def _registrar(mensaje):
    """Lo que cuenta la búsqueda, al registro: avisos y errores siempre; las tiendas sin nada, no."""
    mensaje = str(mensaje).strip()
    if mensaje.startswith("ERROR "):
        registro.log.error(mensaje[6:])
    elif mensaje.startswith("AVISO "):
        registro.log.warning(mensaje[6:])
    elif mensaje.endswith(" 0 resultado(s)") or mensaje.endswith(": 0 resultado(s)"):
        registro.log.debug(mensaje)
    else:
        registro.log.info(mensaje)


def hace_txt(ult, ahora=None):
    """Frescura de los datos, para el tooltip del botón «Actualizar»:
    '2026-12-27T09:14:32' -> 'hace 5 min' / 'hace 3 h' / 'hace 2 días'. None -> ''.
    Reloj del móvil por detrás o por delante (o un segundo recién buscado):
    todo lo que no llegue al minuto es 'ahora mismo'."""
    if not ult:
        return ""
    m = int(((ahora or datetime.now()) - datetime.fromisoformat(ult)).total_seconds() // 60)
    if m < 1:
        return "ahora mismo"
    if m < 60:
        return f"hace {m} min"
    h = m // 60
    if h < 24:
        return f"hace {h} h"
    d = h // 24
    if d < 30:
        return f"hace {d} día" + ("s" if d > 1 else "")
    return "hace más de un mes"


def hace_corto(ult, ahora=None):
    """hace_txt para el pie, donde el sitio es justo: '18 h', '2 días', 'ahora', '+1 mes'."""
    texto = hace_txt(ult, ahora)
    return {"ahora mismo": "ahora", "hace más de un mes": "+1 mes"}.get(texto, texto.removeprefix("hace "))


# El «3 h» del pie (y del tooltip de «Actualizar») sigue contando con la página abierta. Parte de los
# segundos que han pasado según el servidor, así no importa si el reloj del móvil va mal. Los textos, como hace_txt y hace_corto.
JS_HACE = """
(function () {
  var p = document.querySelector('.actualizacion'), t = p.querySelector('time'), b = document.querySelector('button.actualizar'), desde = Date.now() - %d * 1000,
      hora = t.dateTime.replace('T', ' ');
  function texto() {
    var m = Math.floor((Date.now() - desde) / 60000), h = Math.floor(m / 60), d = Math.floor(h / 24);
    return m < 1 ? 'ahora mismo' : m < 60 ? 'hace ' + m + ' min' : h < 24 ? 'hace ' + h + ' h'
         : d < 30 ? 'hace ' + d + ' día' + (d > 1 ? 's' : '') : 'hace más de un mes';
  }
  function pintar() {
    var x = texto();
    t.textContent = x === 'ahora mismo' ? 'ahora' : x === 'hace más de un mes' ? '+1 mes' : x.replace('hace ', '');
    p.title = 'Actualizado ' + x + ' (' + hora + ')';
    if (b) b.title = 'Última actualización: ' + x + ' (' + hora + ')';
  }
  setInterval(pintar, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) pintar(); });
})();
"""


def tiempo_txt(segundos):
    """12 -> '0:12', 135 -> '2:15', 3725 -> '1:02:05' (igual que en JS_PROGRESO)."""
    s = int(max(segundos, 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def lineas_progreso(est):
    """Las dos líneas de la barra de progreso: arriba, lo que se busca; debajo, en
    pequeño, la tienda, la cuenta y lo que queda en cola (el reloj va aparte, a la
    derecha). Espejo de la lógica de JS_PROGRESO para que la barra nazca ya bien
    puesta: el primer «/estado» tarda 1,5 s en llegar."""
    accion = "Buscando" if est["rastreando"] else "Actualizando"
    cuenta = f"{est['hechos']} de {est['total']}" if est["total"] > 1 else ""
    if est["tienda_actual"]:   # un disco, tienda a tienda
        linea = f"{accion} {est['actual']}…" if est["actual"] else f"{accion}…"
        meta = [est["tienda_actual"]]
    elif est["inventarios"] == "comprobar":
        linea = "Comprobando el tamaño de los vendedores de Discogs…"
        meta = [est["solo_tiendas"]] if est["solo_tiendas"] else []
    elif est["inventarios"]:
        linea = "Renovando los inventarios de Discogs…"
        meta = [est["solo_tiendas"]] if est["solo_tiendas"] else []
    elif est["solo_tiendas"]:   # tiendas recién añadidas: todos los discos en ellas
        linea = f"Buscando en tiendas nuevas ({est['solo_tiendas']})…"
        meta = [est["actual"]] if est["actual"] else []
    elif est["actual"]:   # todos los discos, uno a uno
        linea = f"{accion} {est['actual']}…"
        meta = []
    else:
        linea = f"{accion}…"
        meta = []
    meta += [m for m in (cuenta, f"y {est['pendientes']} más en cola" if est["pendientes"] else "") if m]
    return linea, " · ".join(meta)


def euros(c):
    return "—" if c is None else f"{c / 100:.2f} €".replace(".", ",")


def precio(c):
    """El precio para la página: la cifra y el símbolo por separado, para que el €
    vaya más pequeño y apagado (clase .eur) y la cifra sea lo que manda. El €
    sencillo de euros() queda para el texto corrido (cambios, registro)."""
    return "—" if c is None else f"{c / 100:.2f}".replace(".", ",") + "<span class='eur'> €</span>"


def tono_portada(artista):
    """Tono determinista para la inicial de la portada vacía: crc32 del nombre
    normalizado, repartido entre los tonos p0..p7 del CSS. (hash() de Python
    cambia entre ejecuciones; crc32 da siempre el mismo.)"""
    return f"p{zlib.crc32(normalizar(artista or '').encode('utf-8')) % 8}"


def euros_csv(c):
    """Precio en céntimos como euros para el CSV: 1234 -> '12,34'. Sin el símbolo y
    con coma decimal, para que la hoja de cálculo lo entienda como número."""
    return "" if c is None else f"{c / 100:.2f}".replace(".", ",")


def _clave_copia(o):
    """Dos ofertas son copias del mismo disco si coinciden tienda, nombre (sin el
    formato entre paréntesis del final: 'Murmur' = 'Murmur (CD)') y formato sin el
    estado ni la nota entre paréntesis ('CD (disco M, funda M)' = 'CD (2ª mano)' = 'CD').
    Da igual el estado del ejemplar, el sello y si está agotado."""
    nombre = re.sub(r"\s*\([^()]*\b(cd|cds|vinilo|lp)\b[^()]*\)\s*$", "", o["nombre"], flags=re.I)
    formato = re.sub(r"\s*\(.*\)\s*$", "", o["formato"] or "")
    return (o["tienda"], normalizar(nombre), normalizar(formato))


def sin_copias_iguales(ofertas):
    """De las copias de un mismo disco en una tienda (tiendas de segunda mano con
    varios ejemplares) se deja solo la más barata con stock (o la más barata, si
    no hay ninguna con stock); 'copias' dice cuántas había."""
    grupos = {}
    for o in sorted(ofertas, key=lambda o: (not o["en_stock"], o["precio"])):
        grupos.setdefault(_clave_copia(o), []).append(o)
    return [{**g[0], "copias": len(g)} for g in grupos.values()]


def ofertas_de(con, disco_id):
    """Ediciones del disco con su último precio (también descartadas y de tiendas apagadas)."""
    salida = []
    for o in con.execute("SELECT * FROM ofertas WHERE disco_id=?", (disco_id,)):
        actual = con.execute(
            "SELECT precio, en_stock FROM precios WHERE oferta_id=? ORDER BY fecha DESC LIMIT 1", (o["id"],)
        ).fetchone()
        if actual:
            salida.append({**dict(o), "precio": actual["precio"], "en_stock": bool(actual["en_stock"])})
    return salida


def copias_de(con, oferta_id):
    """Ids de la oferta y de sus copias iguales (ver sin_copias_iguales)."""
    fila = con.execute("SELECT disco_id FROM ofertas WHERE id=?", (oferta_id,)).fetchone()
    if not fila:
        return []
    todas = ofertas_de(con, fila["disco_id"])
    esta = next((o for o in todas if o["id"] == oferta_id), None)
    if not esta:
        return [oferta_id]
    return [o["id"] for o in todas if _clave_copia(o) == _clave_copia(esta)]


def datos(con):
    apagadas = db.tiendas_apagadas(con)
    discos = []
    for d in con.execute("SELECT * FROM discos WHERE sin_resultados IS NULL ORDER BY artista COLLATE NOCASE, titulo COLLATE NOCASE"):
        ofertas, descartadas = [], 0
        for o in con.execute("SELECT * FROM ofertas WHERE disco_id=? ORDER BY tienda, nombre", (d["id"],)):
            if o["tienda"] in apagadas:
                continue  # tienda apagada: no se busca ni se enseña
            if o["descartada"]:
                descartadas += 1
                continue
            actual = con.execute(
                "SELECT precio, en_stock FROM precios WHERE oferta_id=? ORDER BY fecha DESC LIMIT 1", (o["id"],)
            ).fetchone()
            if not actual:
                continue
            ofertas.append({**dict(o), "precio": actual["precio"], "en_stock": bool(actual["en_stock"])})
        ofertas = sin_copias_iguales(ofertas)
        en_stock = [o for o in ofertas if o["en_stock"]]
        mejor = min(en_stock, key=lambda o: o["precio"]) if en_stock else None
        discos.append({**dict(d), "ofertas": sorted(ofertas, key=lambda o: (not o["en_stock"], o["precio"])),
                       "mejor": mejor, "descartadas": descartadas})
    return discos


LOGO = (
    "<svg class='logo' viewBox='0 0 32 32' aria-hidden='true'>"
    "<defs><linearGradient id='brillo' x1='0' y1='0' x2='1' y2='1'>"
    "<stop offset='0' stop-color='#c9d6e8'/><stop offset='.3' stop-color='#f3d9f0'/>"
    "<stop offset='.5' stop-color='#d6f0e4'/><stop offset='.7' stop-color='#f6ecc8'/>"
    "<stop offset='1' stop-color='#b9c4d6'/></linearGradient></defs>"
    "<circle cx='16' cy='16' r='15' fill='url(#brillo)' stroke='#8a93a3' stroke-width='1'/>"
    "<path d='M16 5a11 11 0 0 1 11 11' fill='none' stroke='#fff' stroke-width='1.6' stroke-linecap='round' opacity='.8'/>"
    "<path d='M16 27A11 11 0 0 1 5 16' fill='none' stroke='#fff' stroke-width='1.6' stroke-linecap='round' opacity='.5'/>"
    "<circle cx='16' cy='16' r='5' fill='#e9ecf1' stroke='#8a93a3' stroke-width='.8'/>"
    "<circle cx='16' cy='16' r='2' fill='var(--bg)' stroke='#8a93a3' stroke-width='.8'/></svg>")
# Iconos de la pestaña y de los marcadores (Firefox guarda el del marcador a
# partir de estos). favicon.svg sale del mismo dibujo; .ico y .png se generaron
# una vez con Pillow y están en iconos/.
CARPETA_ICONOS = Path(__file__).resolve().parent / "iconos"
CARPETA_FUENTES = Path(__file__).resolve().parent / "fuentes"   # las del tema retro (licencia OFL, al lado de cada una)
ICONOS = {
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/iconos/favicon.svg": (None, "image/svg+xml"),
    "/iconos/icono-180.png": ("icono-180.png", "image/png"),
    "/iconos/icono-512.png": ("icono-512.png", "image/png"),
    "/fuentes/righteous.woff2": (CARPETA_FUENTES / "righteous.woff2", "font/woff2"),
    "/fuentes/nunito.woff2": (CARPETA_FUENTES / "nunito.woff2", "font/woff2"),
}
FAVICON_SVG = (LOGO.replace(" class='logo'", " xmlns='http://www.w3.org/2000/svg'")
               .replace(" aria-hidden='true'", "").replace(" fill='var(--bg)'", " fill='none'"))
# Tema claro, oscuro o retro: lo elegido se recuerda en el navegador; sin elegir, se sigue al sistema.
# El botón va dando la vuelta (el del sistema, el contrario, el retro) y enseña el que viene: así, del
# retro se vuelve siempre de un toque al diseño de cada día.
# Va en la cabecera para que no parpadee el tema equivocado al cargar.
JS_TEMA = """
(function () {
  var raiz = document.documentElement, sistema = window.matchMedia('(prefers-color-scheme: dark)');
  var DIBUJO = { claro: '☀', oscuro: '☾', retro: '✿' };
  var NOMBRE = { claro: 'tema claro', oscuro: 'tema oscuro', retro: 'diseño retro' };
  try { var t = localStorage.getItem('tema'); if (DIBUJO.hasOwnProperty(t)) raiz.dataset.tema = t; } catch (e) {}
  function siguiente() {
    var vuelta = sistema.matches ? ['oscuro', 'claro', 'retro'] : ['claro', 'oscuro', 'retro'];
    return vuelta[(vuelta.indexOf(raiz.dataset.tema || vuelta[0]) + 1) % 3];
  }
  function pintar() {
    var b = document.getElementById('tema'), s = siguiente();
    if (!b) return;
    b.textContent = DIBUJO[s];
    b.title = 'Cambiar a ' + NOMBRE[s];
    b.setAttribute('aria-label', b.title);
  }
  window.cambiarTema = function () {
    var nuevo = siguiente();
    raiz.dataset.tema = nuevo;
    try { localStorage.setItem('tema', nuevo); } catch (e) {}
    pintar();
  };
  document.addEventListener('DOMContentLoaded', pintar);
  if (sistema.addEventListener) sistema.addEventListener('change', pintar);
})();
"""
BOTON_TEMA = "<button type='button' id='tema' class='tema' onclick='cambiarTema()' title='Cambiar a tema oscuro'>☾</button>"
# Exportar como símbolo (flecha descargando a una bandeja): queda igual que el
# botón del tema, deja el valor «Exportar» para el tooltip y el lector de pantalla.
ICONO_REGISTRO = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<path d='M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01'/></svg>")
ICONO_ACTUALIZAR = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<path d='M21 3v6h-6M20.5 15a9 9 0 1 1-2.1-9.4L21 9'/></svg>")
ICONO_RELOJ = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/></svg>")
ICONO_ENVIAR = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<path d='M22 2L11 13M22 2l-7 20-4-9-9-4z'/></svg>")
ICONO_ARRIBA = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<path d='M12 19V5M5 12l7-7 7 7'/></svg>")
ICONO_EXPORTAR = ("<svg viewBox='0 0 24 24' width='16' height='16' fill='none' stroke='currentColor' "
                  "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                  "<path d='M12 15V3'/><path d='M7 10l5 5 5-5'/>"
                  "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/></svg>")

LINKS_ICONOS = ("<link rel='icon' href='/favicon.ico' sizes='48x48'>"
                "<link rel='icon' href='/iconos/favicon.svg' type='image/svg+xml'>"
                "<link rel='apple-touch-icon' href='/iconos/icono-180.png'>")


# Colores del tema oscuro: se usan dos veces (tema del sistema y tema elegido a mano)
OSCURO = ("color-scheme:dark;--bg:#141416;--card:#1e1e21;--ink:#ececee;--muted:#9a9aa0;--line:#2e2e33;--accent:#8fb3ec;"
          "--ok:#6fd3a0;--bad:#f0877e;--ok-bg:#163326;--warn:#f0b866;--warn-bg:#3a2a10;--mejor:rgba(143,179,236,.10);--off:#95959c;"
          "--ini-s:15%;--ini-fondo:21%;--ini-tinta:79%;--seg:#26262b;--seg-act:#3c3c44")

# Tema retro, años setenta: crema, naranja y marrón, con franjas arriba y letra redonda. Solo cambia el
# aspecto: los tamaños y la colocación son los de siempre. Va al final de la hoja, para ganar a lo demás.
RETRO = ("color-scheme:light;--bg:#f6e7c8;--card:#fff7e6;--ink:#4a2415;--muted:#7a4f38;--line:#e8cf9c;--accent:#a83c1a;"
         "--ok:#3d6420;--bad:#a80f35;--ok-bg:#e3e6b4;--warn:#7d4300;--warn-bg:#fbdc96;--mejor:#fae0a4;--off:#7d5640;"
         "--ini-s:36%;--ini-fondo:76%;--ini-tinta:24%;--seg:#edd5a2;--seg-act:#fff7e6")
CSS_RETRO = """
@font-face{font-family:Righteous;src:url(/fuentes/righteous.woff2) format('woff2');font-display:swap}
@font-face{font-family:Nunito;src:url(/fuentes/nunito.woff2) format('woff2');font-weight:200 900;font-display:swap}
:root[data-tema=retro]{@@RETRO@@}
[data-tema=retro] body{font-family:Nunito,ui-rounded,system-ui,sans-serif;font-weight:500}
[data-tema=retro] body::before{content:"";display:block;height:24px;background:linear-gradient(#4a2415 25%,#b5431f 25% 50%,#e07b28 50% 75%,#edb13b 75%)}
[data-tema=retro] :is(h1,h2,.cab .art,.mejor .p,.cifra .p){font-family:Righteous,Nunito,sans-serif;font-weight:400;letter-spacing:0}
[data-tema=retro] h1{color:var(--accent)}
[data-tema=retro] .disco.sin-stock .mejor .p{color:var(--bad)}
/* El mejor precio, en una pegatina naranja como las de las tiendas (.pegatina: solo si hay precio) */
[data-tema=retro] .pegatina{display:inline-block;padding:9px 14px;border-radius:50%;background:#ee7a2e;color:#33160a;line-height:1.1;transform:rotate(-6deg)}
[data-tema=retro] .pegatina .eur{color:inherit}
[data-tema=retro] .pegatina + .s{margin-top:3px}
@media(max-width:600px){[data-tema=retro] .pegatina{padding:7px 11px;margin:5px 0 0 -4px;font-size:18px}[data-tema=retro] .cab .mejor{align-items:center}[data-tema=retro] .pegatina + .s{margin-top:5px}}
[data-tema=retro] :is(.disco,.anadir,.cambios,.cifra,.cambios-precio,.progreso,.grafico,.sin-res ul){border-radius:18px}
[data-tema=retro] .cambios{border-left-width:1px}[data-tema=retro] input[type=checkbox]{accent-color:var(--accent)}
[data-tema=retro] .portada{border-radius:12px}
[data-tema=retro] :is(.acciones button,.anadir input,.anadir form>button,.buscar input,.buscar-en>summary,.descargas a,.descargas button,.abajo a.icono){border-radius:99px}
[data-tema=retro] .seg,[data-tema=retro] .seg :is(a,.activo,button){border-radius:99px}
"""

CSS = """
:root{color-scheme:light;--bg:#f6f5f2;--card:#fff;--ink:#1d1d1f;--muted:#6b6b70;--line:#e4e2dd;--accent:#2f5d9e;
--ok:#1f7a4d;--bad:#c0291f;--ok-bg:#e3f3ea;--warn:#9a5b00;--warn-bg:#fdf0d9;--mejor:rgba(47,93,158,.08);--off:#6d6d72;
--ini-s:26%;--ini-fondo:90%;--ini-tinta:31%;--seg:#e8e6e0;--seg-act:#fff}
@media (prefers-color-scheme:dark){:root:not([data-tema=claro]){@@OSCURO@@}}
:root[data-tema=oscuro]{@@OSCURO@@}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}
header{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:20px}
h1{font-size:22px;margin:0;letter-spacing:-.01em;display:flex;align-items:center;gap:8px;flex-wrap:wrap}h1 .logo{width:28px;height:28px;flex:none}h1 small{font-weight:400;color:var(--muted);font-size:14px}
form{margin:0}button,input{font:inherit}input::placeholder{color:var(--muted);opacity:1}
button{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:6px 12px;cursor:pointer}
button:hover{border-color:var(--accent)}button.primario{background:var(--accent);border-color:var(--accent);color:var(--bg)}
/* Un solo botón relleno en la página: el de la acción principal (.primario). Parar, en rojo pero solo el trazo */
button.parar{border-color:var(--bad);color:var(--bad)}button.parar:hover{border-color:var(--bad);background:var(--bg)}button.parar:disabled{cursor:default;opacity:.7}
button.link{border:none;background:none;color:var(--muted);padding:2px 6px;font-size:13px}button.link:hover{color:var(--ink)}
.anadir{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px;margin-bottom:20px;position:relative}
.anadir form{display:flex;gap:8px;flex-wrap:wrap}
.anadir input{border:1px solid var(--line);background:var(--bg);color:var(--ink);border-radius:8px;padding:6px 10px;flex:1 1 160px;min-width:0}
.artista-fila{display:flex;align-items:center;gap:12px;padding:8px 0;border-top:1px solid var(--line)}
.artista-fila img,.artista-fila .sin-portada{width:56px;height:56px;flex:none;border-radius:6px;object-fit:cover;background:var(--line)}
.artista-fila .t{flex:1;min-width:0}.artista-fila .a{color:var(--muted);font-size:13px}
.artista-fila label{display:flex;align-items:center;gap:12px;flex:1;min-width:0;cursor:pointer}
.artista-fila .ya{color:var(--muted);font-size:13px}
.artista-opciones{display:flex;gap:14px;flex-wrap:wrap;align-items:center;margin:10px 0}
.artista-lista{list-style:none;padding:0;margin:0}.artista-lista li{padding:8px 0;border-top:1px solid var(--line)}
.artista-lista .a{color:var(--muted);font-size:13px}
@media(max-width:600px){.artista-fila{flex-wrap:wrap}.artista-fila .t{flex-basis:calc(100% - 70px)}}
.anadir .caja{flex:1 1 160px}.anadir .caja input{flex:1;padding-right:30px}
/* Añadir en una sola fila: el formulario y, a su derecha, «Discografía» (MusicBrainz), que al
   abrirse despliega el suyo debajo. El summary va posicionado en el hueco que le deja el formulario. */
.anadir>form{margin-right:124px}
.discografia summary{position:absolute;top:10px;right:10px;width:116px;padding:7px 0;text-align:center;cursor:pointer;color:var(--muted);font-size:14px;list-style:none}
.discografia summary::-webkit-details-marker{display:none}
.discografia summary::after{content:" ▾"}.discografia[open] summary::after{content:" ▴"}
.discografia summary:hover{color:var(--ink)}
.discografia form{margin-top:10px;padding-top:10px;border-top:1px solid var(--line)}
.discografia .nota{flex-basis:100%;color:var(--muted);font-size:12px;margin:8px 0 0}
.caja{position:relative;display:flex;min-width:0}
.caja input::-webkit-search-cancel-button{display:none}
.limpiar{position:absolute;right:5px;top:50%;transform:translateY(-50%);width:22px;height:22px;padding:0;border:0;border-radius:50%;background:none;color:var(--muted);font-size:15px;line-height:22px;cursor:pointer}
.limpiar:hover{background:var(--line);color:var(--ink)}
.msg{background:var(--warn-bg);color:var(--warn);border-radius:8px;padding:10px 8px 10px 14px;margin-bottom:16px;white-space:pre-wrap;
display:flex;align-items:flex-start;gap:10px}.msg span{flex:1}
.msg .cerrar{flex:none;width:24px;height:24px;padding:0;border:0;border-radius:50%;background:none;color:inherit;font-size:15px;line-height:24px;cursor:pointer}
.msg .cerrar:hover{background:rgba(0,0,0,.08)}
.rotas{background:var(--warn-bg);color:var(--ink);border-radius:8px;padding:4px 14px;margin-bottom:16px;font-size:14px}
.rotas summary{padding:8px 0;cursor:pointer;font-weight:600;color:var(--warn)}
.rotas .rota{display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;padding:8px 0}.rotas .rota + .rota{border-top:1px solid var(--line)}
.rotas .rota>span{flex:1 1 300px}.rotas b{color:var(--warn)}.rotas a{white-space:nowrap}.rotas button{font-size:14px;padding:5px 12px}
.msg{transition:opacity .4s}.msg.fuera{opacity:0}
.disco{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:14px;overflow:hidden}
.cab{display:flex;align-items:center;gap:16px;padding:12px 16px 12px 12px;flex-wrap:wrap}
/* Dos líneas junto a la portada: el artista y, debajo, el título con su año. El guion queda
   en el texto (para copiarlo o leerlo en voz alta), pero no se ve: lo separa el salto de línea */
.cab .nombre{flex:1 1 240px;line-height:1.3;overflow-wrap:anywhere}.cab .art{display:block;font-size:18px;font-weight:600;letter-spacing:-.005em}
.cab .tit{font-size:16px}.cab .anio{color:var(--muted);font-size:14px}
.cab .guion{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.disco.sin-stock .cab .art,.disco.sin-stock .cab .tit{color:var(--bad)}
.mejor{text-align:right}.mejor .p{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
.mejor .s{font-size:12px;color:var(--muted)}
/* El precio grande es un enlace a la oferta: mismo color y trazo que el texto, y
   solo al pasar (o al foco) se subraya, para que se sepa que se puede pulsar */
.mejor .p a{color:inherit;text-decoration:none}
.mejor .p a:hover,.mejor .p a:focus-visible{text-decoration:underline}
.chip{display:inline-block;font-size:12px;border-radius:99px;padding:1px 8px;margin-left:6px;vertical-align:2px}
.chip.obj{border:1px solid var(--line);color:var(--muted)}
/* Anchos fijos: antes, el ancho del nombre de cada tienda movía la columna Edición
   de un sitio a otro de una tarjeta a otra (hasta unos 85 px). Tienda y Precio
   quedan clavadas y la Edición se queda con el resto. */
table{width:100%;table-layout:fixed;border-collapse:collapse;font-size:14px}
table th:nth-child(1){width:170px}   /* cabe la tienda más larga sin partirse */
table th:nth-child(3){width:107px}
table th:nth-child(4){width:42px}
td.edicion{overflow-wrap:anywhere}
/* El formato solo sale cuando dice algo que no sea «CD» a secas: 2xCD, Promo, el estado… */
.fmt{display:inline-block;max-width:100%;margin-right:2px;padding:0 6px;border:1px solid var(--line);border-radius:5px;color:var(--muted);
font-size:12px;line-height:18px;vertical-align:1px}
/* De cada disco se ven las MAX_TIENDAS_VISTA primeras ofertas; el resto, con «Ver N más» */
.disco:not(.completo) tr.extra{display:none}
.mas{display:block;width:100%;padding:10px 16px;border:0;border-top:1px solid var(--line);border-radius:0;background:none;color:var(--accent);
font:inherit;font-size:14px;text-align:left;cursor:pointer}
.mas:hover{background:var(--mejor)}.mas svg{margin-left:5px;vertical-align:-1px}
td,th{padding:8px 16px;border-top:1px solid var(--line);text-align:left;vertical-align:middle}
th{font-weight:500;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
th.num{text-align:right}   /* la cabecera PRECIO, alineada con las cifras, no a la izquierda de su columna */
/* El € va aparte, más pequeño y apagado: la cifra es la noticia, el símbolo es contexto */
.eur{font-size:.75em;font-weight:400;color:var(--muted)}
td.quitar{padding-left:4px}td.quitar button{color:var(--off);font-size:13px}td.quitar button:hover{color:var(--ink)}
.descartadas{padding:6px 16px 12px;color:var(--muted);font-size:13px}.descartadas button{font-size:13px}
tr.agotado td{color:var(--off)}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
tr.ganadora td{background:var(--mejor)}tr.ganadora td.num{font-weight:600}
.copias{color:var(--muted);font-size:12px;margin-left:4px}
.vacio{padding:10px 16px 14px;color:var(--muted);font-size:14px}
/* Lista vacía: qué hace la app y un par de discos para probar */
.bienvenida{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:36px 20px 32px;text-align:center}
.bienvenida .logo{width:64px;height:64px}
.bienvenida h2{font-size:20px;margin:12px 0 6px;letter-spacing:-.01em}
.bienvenida p{max-width:520px;margin:0 auto;color:var(--muted)}
.bienvenida .prueba{margin-top:22px;font-size:14px}
.bienvenida .ejemplos{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:10px}
.bienvenida .ejemplos button{border-radius:99px;font-size:14px;padding:8px 14px}
/* Página de un disco (/disco/N): mínimo, gráfico y cambios del mejor precio */
.ficha{display:flex;align-items:center;gap:16px;margin:0 0 20px}.ficha h2{margin:0;font-size:22px;line-height:1.25}.ficha .sub{color:var(--muted);font-size:16px}
.cifras{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-bottom:12px}
.cifra{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.cifra .que{color:var(--muted);font-size:13px}.cifra .p{font-size:28px;font-weight:600;line-height:1.3}
.cifra .p .eur{font-size:18px;font-weight:400;color:var(--muted)}.cifra .nota{font-size:14px;color:var(--muted);overflow-wrap:anywhere}
.veredicto{margin:0 2px 20px}.veredicto.minimo{color:var(--ok);font-weight:600}
.grafico{margin:0 0 20px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.grafico figcaption{font-weight:600;margin-bottom:16px}.grafico .nota{margin:10px 0 0;font-size:13px;color:var(--muted)}
.trazado{position:relative;height:220px;margin:0 8px 0 50px;touch-action:pan-y}
.trazado svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.trazado .rejilla{position:absolute;left:0;right:0;border-top:1px solid var(--line)}
.trazado .rejilla span{position:absolute;right:100%;top:-9px;padding-right:8px;font-size:12px;line-height:18px;color:var(--muted);white-space:nowrap;font-variant-numeric:tabular-nums}
.trazado .punto{position:absolute;box-sizing:border-box;width:12px;height:12px;margin:-6px;border-radius:50%;background:var(--accent);border:2px solid var(--card)}
.trazado .punto.min{background:var(--ok)}
.trazado .rotulo{position:absolute;margin-top:9px;font-size:12px;line-height:16px;font-weight:600;white-space:nowrap}
.trazado .guia{position:absolute;top:0;bottom:0;border-left:1px solid var(--muted);pointer-events:none}
.trazado .globo{position:absolute;top:0;z-index:1;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);box-shadow:0 4px 12px rgba(0,0,0,.12);
font-size:13px;line-height:1.4;white-space:nowrap;pointer-events:none}.trazado .globo b{display:block;font-size:15px}
.fechas{display:flex;justify-content:space-between;margin:8px 8px 0 50px;font-size:12px;color:var(--muted)}
.cambios-precio{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;margin-bottom:12px}
.cambios-precio table{table-layout:auto}.cambios-precio table th:nth-child(n){width:auto}
.cambios-precio .baja{color:var(--ok)}.cambios-precio .sube{color:var(--bad)}.cambios-precio td:first-child{white-space:nowrap}
@media(max-width:600px){.cambios-precio td,.cambios-precio th{padding:8px 10px}.cifra{padding:12px}.cifra .p{font-size:24px}}
.descargas{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.descargas a{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:6px 12px;text-decoration:none;cursor:pointer}
.pasos{margin:0 0 4px;padding:0 16px 0 36px;font-size:14px;line-height:1.6}.pasos li{margin-bottom:8px}.pasos code{overflow-wrap:anywhere}
.descargas a:hover{border-color:var(--accent)}
.cambios{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);border-radius:12px;padding:10px 16px;margin-bottom:14px;font-size:14px}
.cambios p{margin:0}
.cambios summary{cursor:pointer;color:var(--muted);display:inline-block;margin-top:6px;font-size:13px}
.cambios summary:hover{color:var(--ink)}
.cambios ul{list-style:none;margin:6px 0 2px;padding:0;font-size:13px}
.cambios li{padding:5px 0;border-top:1px solid var(--line)}
.cambios li:first-child{border-top:0}
pre.registro .mal{color:var(--bad)}
pre.registro{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;font-size:12px;line-height:1.5;white-space:pre-wrap;word-break:break-word;overflow-x:auto}
/* Pie: una sola fila (dos en móviles muy estrechos). «Discos sin resultado» a la izquierda y las utilidades a la derecha; estas
   van fuera del <details> (si no, se esconderían al plegarlo), colocadas a la altura de su título. */
.abajo{position:relative;margin-top:24px}
.utiles{display:flex;gap:8px;align-items:center;justify-content:flex-end;min-height:34px}
.sin-res + .utiles{position:absolute;top:0;right:0}
.sin-res summary{line-height:34px;width:fit-content;white-space:nowrap}
.abajo .actualizacion{display:inline-flex;align-items:center;gap:5px;color:var(--muted);font-size:14px;white-space:nowrap;margin-right:4px}
.abajo .actualizacion svg{width:14px;height:14px}
.abajo a.icono{display:flex;align-items:center;justify-content:center;width:34px;height:34px;box-sizing:border-box;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--muted)}
.abajo a.icono:hover,.abajo a.icono:focus-visible{border-color:var(--accent);color:var(--ink)}
.oculto{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
@media(max-width:380px){.utiles{gap:6px}.sin-res summary,.abajo .actualizacion{font-size:13px}.abajo .actualizacion{margin-right:0;gap:4px}}
@media(max-width:350px){.sin-res + .utiles{position:static;margin-top:4px}}
.sin-res{font-size:14px}.sin-res summary{cursor:pointer;color:var(--muted)}.sin-res summary:hover{color:var(--ink)}
.sin-res .nota{color:var(--muted);font-size:13px;margin:8px 0}.sin-res ul{list-style:none;margin:0;padding:0;
background:var(--card);border:1px solid var(--line);border-radius:12px}
.sin-res li{display:flex;align-items:center;gap:6px;padding:8px 10px 8px 16px;border-top:1px solid var(--line)}
.sin-res li:first-child{border-top:0}.sin-res li>span{flex:1}.sin-res .art{font-weight:600}
.sin-res .tit{color:var(--muted)}.sin-res .fecha{color:var(--off);white-space:nowrap;font-size:13px}
/* El nombre del disco es un enlace a Discogs: se ve como el texto de siempre y al
   pasar (o al foco) se subraya, igual que el precio grande de la lista */
.sin-res .album{color:inherit;text-decoration:none}
.sin-res .album:hover,.sin-res .album:focus-visible{text-decoration:underline}
.sin-res .todos{margin-top:6px;display:flex;align-items:center;gap:6px;color:var(--muted)}
.portada{width:64px;height:64px;border-radius:6px;object-fit:cover;flex:none;background:var(--line);
box-shadow:0 1px 2px rgba(0,0,0,.15)}
.portada.vacia{display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:600;box-shadow:none;
background:hsl(var(--ini-h,215),var(--ini-s,26%),var(--ini-fondo,90%));color:hsl(var(--ini-h,215),var(--ini-s,26%),var(--ini-tinta,31%))}
/* Un tono apagado por artista (la clase la reparte web.tono_portada, determinista) */
.portada.vacia.p0{--ini-h:215}.portada.vacia.p1{--ini-h:145}.portada.vacia.p2{--ini-h:42}.portada.vacia.p3{--ini-h:8}
.portada.vacia.p4{--ini-h:255}.portada.vacia.p5{--ini-h:180}.portada.vacia.p6{--ini-h:95}.portada.vacia.p7{--ini-h:340}
/* La portada es un enlace a Discogs: al pasar (o al foco) la imagen se apaga un
   poco, la señal de que se puede pulsar. El enlace ciña la imagen: sin saltos de
   línea raros (line-height:0) y con su esquina redondeada para el contorno de foco */
.enlace-portada{display:block;flex:none;line-height:0;border-radius:6px}
.enlace-portada .portada{transition:opacity .15s}
.enlace-portada:hover .portada,.enlace-portada:focus-visible .portada{opacity:.8}
button:disabled{opacity:.6;cursor:default}
/* La barra, fija arriba mientras se recorre la lista larga (position:sticky; el
   z-index 3 la deja por debajo del fondo de la hoja de tiendas, que va a partir
   de 4). En dos líneas: arriba, lo que se busca, con el ancho entero para no
   recortar nada; debajo, en pequeño, la tienda, la cuenta y la cola, con el
   reloj clavado a la derecha. La sombra la separa de lo que pasa por debajo. */
.progreso{position:sticky;top:0;z-index:3;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;
display:flex;flex-wrap:wrap;align-items:baseline;gap:0 12px;padding:7px 14px 10px;margin-bottom:14px;box-shadow:0 4px 12px rgba(0,0,0,.06)}
.progreso .txt{font-size:14px;color:var(--ink)}
.progreso .meta{flex:1;display:flex;align-items:baseline;gap:12px;font-size:12px;color:var(--muted)}
.progreso .detalle{flex:1;min-width:0}
.progreso .tiempo{white-space:nowrap;font-variant-numeric:tabular-nums}
.progreso .barra{position:absolute;left:0;right:0;bottom:0;height:3px;background:var(--line)}
.progreso .barra div{height:100%;width:0;background:var(--accent);transition:width .4s}
.acciones{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
button.tema{padding:5px 9px;line-height:1;font-size:17px}
button.icono{padding:5px 8px;line-height:1}
button.icono svg{display:block}
button.actualizar svg{display:none}
.vista{display:flex;justify-content:space-between;align-items:center;gap:10px 18px;flex-wrap:wrap;
font-size:14px;margin:-6px 2px 14px}
.vista .orden,.vista .filtros{display:flex;align-items:center;gap:4px 16px;flex-wrap:wrap}
.vista .orden{gap:4px}.vista .etq{color:var(--muted);margin-right:6px}
.vista .orden a,.vista .orden .activo{padding:3px 10px;border-radius:99px;border:1px solid transparent}
.vista .orden .activo{background:var(--card);border-color:var(--line);color:var(--ink);font-weight:500}
.vista .orden a{color:var(--muted)}.vista .orden a:hover{color:var(--ink);text-decoration:none}
/* Con la lista filtrada por una tienda: cuál es, cuántos discos tiene y cómo quitar el filtro */
.solo-tienda{display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;margin:0 2px 12px;padding:8px 14px;border-radius:10px;background:var(--mejor);font-size:14px}
.solo-tienda a{margin-left:auto;white-space:nowrap;padding:3px 0}
a.tienda{white-space:nowrap}a.tienda,a.historial,a.rym{color:inherit;text-decoration:underline;text-decoration-color:var(--line);text-underline-offset:3px}
a.tienda:hover,a.historial:hover,a.rym:hover{color:var(--accent);text-decoration-color:currentColor}
[hidden]{display:none!important}
/* La chapa «Discogs», reducida a un iconito con forma de disco: el texto se esconde
   (font-size:0), ::after pinta el símbolo y el title del span sigue explicando
   «Vendedor de Discogs» al pasar el ratón. Menos ruido repetido en cada fila. */
.origen{display:inline-block;font-size:0;border:0;padding:0;margin-left:3px;line-height:1;vertical-align:1px;white-space:nowrap}
.origen::after{content:"◉";font-size:11px;color:var(--muted)}
.buscar{display:flex;align-items:center;gap:10px;margin:-6px 2px 14px;font-size:14px}
.buscar .caja{flex:1 1 220px}   /* el buscador ocupa el ancho; el selector de tiendas, al lado */
.buscar .caja input{flex:1;min-width:0;padding:6px 30px 6px 31px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink)}
.buscar .caja .lupa{position:absolute;left:9px;top:50%;transform:translateY(-50%);display:flex;color:var(--muted);pointer-events:none}
.buscar-en{position:relative;margin-left:auto;color:var(--muted)}
/* El selector de tiendas es un botón de verdad: icono, nombre, cuántas se buscan y un chevron que gira */
.buscar-en summary{cursor:pointer;list-style:none;display:inline-flex;align-items:center;gap:8px;padding:6px 11px;
border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font-size:14px;white-space:nowrap}
.buscar-en summary::-webkit-details-marker{display:none}
.buscar-en summary:hover,.buscar-en[open] summary{border-color:var(--accent)}
.buscar-en summary .icono,.buscar-en summary .chev{display:flex;color:var(--muted)}
.buscar-en[open] summary .chev{transform:rotate(180deg)}
.buscar-en .cuenta-tiendas{background:var(--line);color:var(--ink);border-radius:99px;font-size:12px;line-height:1;padding:3px 7px;font-variant-numeric:tabular-nums}
/* La hoja lateral: panel fijo a la derecha (en móvil, a todo lo ancho) con un fondo
   que apaga la página. Arriba, buscador, orden y filtro; en medio, la lista con
   scroll; abajo, la nota y «Guardar», clavadas al pie de la hoja. */
details.buscar-en[open]::before{content:"";position:fixed;inset:0;background:rgba(15,15,18,.36);z-index:4;
 animation:hoja-fondo .22s ease-out}
@keyframes hoja-fondo{from{opacity:0}}
.buscar-en form{position:fixed;top:0;right:0;bottom:0;left:auto;width:min(380px,100vw);max-height:none;background:var(--card);color:var(--ink);
 border-radius:0;border:0;border-left:1px solid var(--line);box-shadow:-14px 0 34px rgba(0,0,0,.20);
 padding:0;display:flex;flex-direction:column;z-index:10;animation:hoja-entra .22s ease-out}
@keyframes hoja-entra{from{transform:translateX(30px)}}
.buscar-en .hoja-cab{display:flex;align-items:center;gap:10px;padding:14px 16px 12px;border-bottom:1px solid var(--line);flex:none}
.buscar-en .hoja-cab .titulo{flex:1;font-weight:600;font-size:15px;display:flex;align-items:center;gap:8px;min-width:0}
.buscar-en .hoja-cab .titulo .icono{display:flex;color:var(--muted)}
.buscar-en .hoja-cab .cerrar{padding:5px 10px;line-height:1;color:var(--muted);font-size:14px}
.buscar-en .hoja-buscar{position:relative;margin:12px 14px 0;flex:none}
.buscar-en .hoja-buscar input{width:100%;box-sizing:border-box;padding:8px 30px 8px 32px;border:1px solid var(--line);
 border-radius:10px;background:var(--card);color:var(--ink);font-size:14px}
.buscar-en .hoja-buscar .lupa{position:absolute;left:10px;top:50%;transform:translateY(-50%);display:flex;color:var(--muted);pointer-events:none}
.buscar-en .hoja-buscar .limpiar{position:absolute;right:6px;top:50%;transform:translateY(-50%);border:0;background:none;
 color:var(--muted);padding:4px;line-height:1;font-size:13px}
.buscar-en .hoja-buscar .limpiar:hover{color:var(--ink)}
.buscar-en .hoja-controles{display:flex;align-items:center;gap:10px;padding:10px 14px 0;flex:none}
.buscar-en .hoja-controles .seg.mini button{padding:0 14px;min-width:0}   /* con texto, no como el conmutador de iconos */
.buscar-en .hoja-controles .solo{margin-left:auto;display:flex;align-items:center;gap:7px;font-size:13px;color:var(--muted);
 cursor:pointer;white-space:nowrap}
.buscar-en .hoja-controles .solo input{accent-color:var(--accent)}
.buscar-en .hoja-lista-cab{display:flex;align-items:center;padding:14px 16px 6px;font-size:12px;color:var(--muted);
 text-transform:uppercase;letter-spacing:.04em;flex:none}
.buscar-en .hoja-lista-cab .leyenda{margin-left:10px;text-transform:none;letter-spacing:0}
.buscar-en .hoja-lista-cab .links{margin-left:auto;text-transform:none;letter-spacing:0;display:flex;align-items:center}
.buscar-en .hoja-lista-cab button.link{font-size:12.5px;padding:0 4px}
.buscar-en .filas-tiendas{flex:1;overflow-y:auto;padding:2px 10px 10px;display:flex;flex-direction:column;gap:2px}
.buscar-en .filas-tiendas label{display:flex;align-items:center;gap:7px;padding:7px 8px;border-radius:8px;cursor:pointer;
 min-width:0;white-space:nowrap}
.buscar-en .filas-tiendas label:hover{background:var(--seg)}
.buscar-en .nombre-t{overflow:hidden;text-overflow:ellipsis;min-width:0}
.buscar-en .ciudad{color:var(--muted);flex:none}
.buscar-en .cuenta{margin-left:auto;padding-left:8px;color:var(--off);font-variant-numeric:tabular-nums;flex:none}
.buscar-en .cuenta.hay{color:var(--ink);font-weight:600}
.buscar-en a.cuenta{margin:-6px -6px -6px auto;padding:6px;border-radius:6px;text-decoration:underline;text-decoration-color:var(--off);text-underline-offset:3px}
.buscar-en a.cuenta:hover{color:var(--accent);background:var(--card);text-decoration-color:currentColor}
.buscar-en .web{color:var(--muted);padding:0 4px;border-radius:4px;flex:none}
.buscar-en .web:hover{color:var(--accent);background:var(--line);text-decoration:none}
.buscar-en .vacio-t{color:var(--muted);font-size:13px;padding:16px 10px;margin:0}
.buscar-en .pie-tiendas{flex:none;display:flex;flex-direction:column;gap:10px;margin:0;padding:12px 16px;
 border-top:1px solid var(--line);font-size:12px;color:var(--muted)}
.buscar-en .pie-tiendas button{align-self:flex-end}
.vista .n{color:var(--muted)}.vista .n:empty{display:none}
.vista .filtros{gap:4px 10px}
button.exp{line-height:0}
html.contraido .disco:not(.abierto) table,html.contraido .disco:not(.abierto) .mas,html.contraido .disco:not(.abierto) .descartadas{display:none}
.exp{display:none}html.contraido .exp{display:inline-block}button.exp{font-size:12px;padding:2px 6px}
/* El orden, como control segmentado: se ve de un vistazo cuál está puesto */
.seg{display:inline-flex;align-items:stretch;gap:2px;padding:3px;border-radius:11px;background:var(--seg);max-width:100%}
.seg a,.seg .activo{display:flex;align-items:center;justify-content:center;padding:4px 16px;border-radius:8px;white-space:nowrap}
.seg .activo{background:var(--seg-act);color:var(--ink);font-weight:500;box-shadow:0 1px 2px rgba(0,0,0,.12)}
.seg a{color:var(--ink);opacity:.72;text-decoration:none}
.seg a:hover{opacity:1;text-decoration:none}
.seg.mini{padding:2px;border-radius:10px}
.seg.mini button{border:0;background:none;color:var(--ink);opacity:.72;padding:0;border-radius:8px;min-width:40px;min-height:30px;display:flex;align-items:center;justify-content:center;cursor:pointer}
.seg.mini button:hover{opacity:1}
.seg.mini button.activo{background:var(--seg-act);opacity:1;box-shadow:0 1px 2px rgba(0,0,0,.12)}
/* Chips de filtro: «Agotados» enciende al enseñar las agotadas; «Sin resultado» salta a su lista */
.chip-f{display:inline-flex;align-items:center;gap:7px;padding:6px 13px;border:1px solid var(--line);border-radius:99px;background:var(--card);color:var(--ink);font-size:14px;text-decoration:none;white-space:nowrap}
.chip-f:hover{border-color:var(--accent);text-decoration:none;color:var(--ink)}
.badge{display:inline-block;background:var(--line);color:var(--ink);border-radius:99px;font-size:12px;line-height:1;padding:3px 7px;font-variant-numeric:tabular-nums}
.vista .n .badge,.sin-res summary .badge{margin-left:3px}
.chip-f.encendida{background:var(--accent);border-color:var(--accent);color:var(--bg)}
.chip-f.encendida .badge{background:rgba(0,0,0,.16);color:inherit}
.chip-f.apagada{color:var(--muted);cursor:default}
.chip-f.apagada:hover{border-color:var(--line);color:var(--muted)}
.chip-f .t-corta{display:none}
/* Móvil: tres filas apiladas; el orden a todo lo ancho y todo pulsable a unos 44 px */
@media(max-width:600px){
.vista{flex-direction:column;align-items:stretch;gap:8px}
.vista > .seg{width:100%}   /* solo el del orden; el conmutador (dentro de .filtros) mide lo suyo */
.seg:not(.mini) a,.seg:not(.mini) .activo{flex:1;padding:9px 10px}
.vista .filtros{gap:8px}
.vista .n{display:none}
.chip-f{font-size:13px;padding:9px 10px;min-height:42px}
.chip-f .badge{font-size:11px}
.seg.mini{margin-left:auto}
.seg.mini button{min-width:38px;min-height:40px}
.buscar-en summary{padding:10px 12px}
.buscar-en summary .txt{display:none}
.buscar-en form{width:100vw;border-left:0}
.buscar-en .filas-tiendas{padding:2px 8px 8px}
.buscar-en .ciudad{display:none}   /* en la hoja a toda pantalla sobran 12 px por fila */
.buscar-en .hoja-controles .seg.mini button{min-height:36px}   /* pulsable de verdad también en el móvil */
.buscar-en .hoja-buscar{margin:12px 12px 0}
.buscar-en .hoja-controles{padding:10px 12px 0}
.buscar .caja input{padding-top:9px;padding-bottom:9px}
/* Las ofertas, en dos líneas: tienda y precio arriba, edición y formato debajo. Así el
   precio se ve siempre, sin deslizar la tabla. La ✕ ocupa las dos líneas, para el dedo. */
.tabla table,.tabla tbody{display:block}
.tabla tr{display:grid;grid-template-columns:minmax(0,1fr) auto 44px;grid-template-areas:'tienda precio quitar' 'edicion edicion quitar';
row-gap:2px;padding:9px 4px 9px 16px;border-top:1px solid var(--line)}
.tabla tr.cabecera{display:none}
.tabla td{display:block;padding:0;border:0}
.tabla td.t{grid-area:tienda}.tabla td.edicion{grid-area:edicion;font-size:13px}
.tabla td.num{grid-area:precio;padding-left:12px;font-size:15px}
.tabla td.quitar{grid-area:quitar;display:flex}
.tabla td.quitar form{display:flex;flex:1}.tabla td.quitar button{flex:1;min-height:40px;padding:0}
.tabla tr.ganadora{background:var(--mejor)}.tabla tr.ganadora td{background:none}
.mas{padding:12px 16px}
/* Todo lo de arriba, más junto: cabecera en una línea, añadir en dos y el progreso en dos líneas fijas
   (si no, saltaría de una a dos según lo largo que fuera cada disco) */
main{padding-top:16px}
header{gap:8px;margin-bottom:14px}h1{font-size:20px;gap:6px}h1 .logo{width:24px;height:24px}
.acciones{gap:8px;flex-wrap:nowrap}
.progreso .txt,.progreso .meta{flex:1 0 100%}
.anadir{margin-bottom:18px}
.anadir>form{margin-right:0}.anadir>form .caja{flex:1 1 calc(50% - 4px)}
.anadir input,.anadir button:not(.limpiar){min-height:42px}
.anadir>form>button{flex:0 0 calc(50% - 4px)}
.discografia summary{top:60px;width:calc(50% - 14px);padding:10px 0}   /* segunda fila: 10 + 42 + 8 */
/* Cabecera de cada disco: la portada a la izquierda; a su lado, el nombre y, debajo, precio y botones */
.cab{display:grid;grid-template-columns:64px minmax(0,1fr) auto auto auto;gap:0;padding:12px 4px 10px 12px}
.cab .enlace-portada{grid-row:1/3;align-self:start}
.cab .nombre{grid-column:2/-1;padding:0 12px}.cab .art{font-size:17px}.cab .tit{font-size:15px}
.cab .mejor{grid-column:2;text-align:left;padding-left:12px;display:flex;flex-wrap:wrap;align-items:baseline;gap:0 8px}
.cab .exp{grid-column:3}.cab form:nth-last-child(2){grid-column:4}.cab form:last-child{grid-column:5}
.cab .exp,.cab form button{min-width:40px;min-height:40px}
.mejor .p{font-size:20px}.mejor .p,.mejor .s{white-space:nowrap}
}
/* En los móviles más estrechos la portada cede sitio al precio */
@media(max-width:359px){
.portada{width:56px;height:56px}.cab{grid-template-columns:56px minmax(0,1fr) auto auto auto}
.cab .exp,.cab form button{min-width:36px}
}
/* En pantallas muy estrechas los chips y el conmutador no caben en una fila: se acorta la etiqueta */
@media(max-width:400px){
.chip-f .t-corta{display:inline}
.chip-f .t-larga{display:none}
h1{font-size:18px}.acciones{gap:6px}
}
/* En el móvil, «Actualizar» es la flecha (la misma que la de cada disco) y «Parar», un cuadrado: con cinco botones no cabe la palabra */
@media(max-width:480px){
button.actualizar{padding:5px 8px;line-height:1;border-color:var(--accent);color:var(--accent)}
button.actualizar span{display:none}button.actualizar svg{display:block}
.acciones button.parar{font-size:0}button.parar::before{content:'';width:12px;height:12px;border-radius:2px;background:currentColor}   /* ■ */
.acciones button{min-width:36px;min-height:36px;display:flex;align-items:center;justify-content:center}
}
@media(max-width:385px){.chip-f .flecha{display:none}.chip-f{padding:9px 8px;gap:5px}.vista .filtros{gap:6px}}
@media(max-width:385px){
header{gap:4px}h1{font-size:17px;gap:4px}h1 .logo{width:20px;height:20px}.acciones{gap:4px}
.acciones button{padding:5px 6px;font-size:14px;min-width:34px;min-height:36px}
}
@media(max-width:350px){h1{font-size:15px}h1 .logo{display:none}}
""".replace("@@OSCURO@@", OSCURO) + CSS_RETRO.replace("@@RETRO@@", RETRO)
# Chevrones finos (hacia la derecha: cerrado; hacia abajo: abierto), como los de los bloques de Claude
CHEVRON_DER = ("<svg viewBox='0 0 16 16' width='12' height='12' aria-hidden='true'><path d='M6 3.5 10.5 8 6 12.5' fill='none' "
               "stroke='currentColor' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'/></svg>")
CHEVRON_ABAJO = ("<svg viewBox='0 0 16 16' width='12' height='12' aria-hidden='true'><path d='M3.5 6 8 10.5 12.5 6' fill='none' "
                 "stroke='currentColor' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'/></svg>")
# Iconos de la barra sobre la lista: la lupa del buscador, la tienda del selector de tiendas,
# la flecha del salto a «Sin resultado» y las dos vistas (detallada con tablas, compacta solo cabeceras)
ICONO_LUPA = ("<svg viewBox='0 0 24 24' width='15' height='15' fill='none' stroke='currentColor' stroke-width='2' "
              "stroke-linecap='round' aria-hidden='true'><circle cx='11' cy='11' r='7'/><path d='m20 20-3.5-3.5'/></svg>")
ICONO_TIENDA = ("<svg viewBox='0 0 24 24' width='15' height='15' fill='none' stroke='currentColor' stroke-width='2' "
                "stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                "<path d='m4 4 16 0 2 6-20 0 2-6Z'/><path d='M4.5 10v9a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-9'/>"
                "<path d='M9.5 20v-5h5v5'/></svg>")
FLECHA_ABAJO = ("<svg viewBox='0 0 16 16' width='12' height='12' fill='none' stroke='currentColor' "
                "stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                "<path d='M8 3v9.5'/><path d='m4.5 9 3.5 3.5 3.5-3.5'/></svg>")
ICONO_DETALLE = ("<svg viewBox='0 0 16 16' width='15' height='15' fill='none' stroke='currentColor' stroke-width='1.9' "
                 "stroke-linecap='round' aria-hidden='true'><path d='M2.5 4.2h11'/><path d='M2.5 8h11'/><path d='M2.5 11.8h11'/></svg>")
ICONO_COMPACTO = ("<svg viewBox='0 0 16 16' width='15' height='15' fill='currentColor' aria-hidden='true'>"
                  "<rect x='2' y='3' width='12' height='4.4' rx='1.6'/><rect x='2' y='8.6' width='12' height='4.4' rx='1.6'/></svg>")

# Conmutador de la vista de la lista: detallada (tablas de tiendas) o compacta (se recuerda en el navegador)
JS_CONTRAER = """
(function () {
  var raiz = document.documentElement, DER = "@DER@", ABAJO = "@ABAJO@";
  try { if (localStorage.getItem('contraer') === '1') raiz.classList.add('contraido'); } catch (e) {}
  // Discos abiertos a mano en la vista compacta («abiertos») y con todas sus tiendas a la vista («completos»)
  function leer(clave) {
    try { return JSON.parse(localStorage.getItem(clave) || '[]'); } catch (e) { return []; }
  }
  function guardar(clave, lista) { try { localStorage.setItem(clave, JSON.stringify(lista)); } catch (e) {} }
  function recordar(clave, id, si) {
    var lista = leer(clave).filter(function (x) { return x !== id; });
    if (si) lista.push(id);
    guardar(clave, lista);
  }
  function pintarMas(s) {
    var b = s.querySelector('.mas');
    if (!b) return;
    var c = s.classList.contains('completo');
    b.innerHTML = c ? 'Ver menos' : 'Ver ' + b.dataset.n + ' más' + ABAJO;
    b.setAttribute('aria-expanded', c ? 'true' : 'false');
  }
  function pintarDisco(s) {
    var b = s.querySelector('.exp');
    if (!b) return;
    var a = s.classList.contains('abierto');
    b.innerHTML = a ? ABAJO : DER;
    b.title = a ? 'Ocultar las tiendas de este disco' : 'Mostrar las tiendas de este disco';
    b.setAttribute('aria-expanded', a ? 'true' : 'false');
  }
  function pintar() {
    // El conmutador enseña las dos vistas: queda marcada la que está puesta
    var c = raiz.classList.contains('contraido');
    var d = document.getElementById('ver-detalle'), k = document.getElementById('ver-compacto');
    if (d) { d.classList.toggle('activo', !c); d.setAttribute('aria-pressed', c ? 'false' : 'true'); }
    if (k) { k.classList.toggle('activo', c); k.setAttribute('aria-pressed', c ? 'true' : 'false'); }
    var lista = leer('abiertos'), completos = leer('completos');
    document.querySelectorAll('.disco').forEach(function (s) {
      if (lista.indexOf(s.id) >= 0) s.classList.add('abierto');
      if (completos.indexOf(s.id) >= 0) s.classList.add('completo');
      pintarDisco(s);
      pintarMas(s);
    });
  }
  window.fijarVista = function (compacta) {
    if (compacta === raiz.classList.contains('contraido')) return;
    raiz.classList.toggle('contraido', compacta);
    try { localStorage.setItem('contraer', compacta ? '1' : '0'); } catch (e) {}
    if (compacta) {  // pasar a compacta cierra también los discos que se habían abierto a mano
      guardar('abiertos', []);
      document.querySelectorAll('.disco.abierto').forEach(function (s) { s.classList.remove('abierto'); });
    }
    pintar();
  };
  window.alternarDisco = function (boton) {
    var s = boton.closest('.disco'), abierto = s.classList.toggle('abierto');
    recordar('abiertos', s.id, abierto);
    pintarDisco(s);
  };
  window.alternarMas = function (boton) {
    var s = boton.closest('.disco'), completo = s.classList.toggle('completo');
    recordar('completos', s.id, completo);
    pintarMas(s);
    if (!completo) boton.scrollIntoView({block: 'nearest'});   // al encoger una lista larga, no perder el disco de vista
  };
  document.addEventListener('DOMContentLoaded', pintar);
})();
""".replace("@DER@", CHEVRON_DER).replace("@ABAJO@", CHEVRON_ABAJO)
ESTILO = f"<script>{JS_TEMA}{JS_CONTRAER}</script><style>{CSS}</style>"


JS_LIMPIAR = """
(function () {
  // Botón ✕ de las cajas de texto (.caja): solo se ve si hay algo escrito; al
  // pulsarlo borra, avisa a quien escuche la caja (p. ej. el buscador) y deja el cursor.
  document.querySelectorAll('.caja').forEach(function (c) {
    var caja = c.querySelector('input'), boton = c.querySelector('.limpiar');
    function mirar() { boton.hidden = !caja.value; }
    caja.addEventListener('input', mirar);
    boton.addEventListener('click', function () {
      caja.value = ''; caja.dispatchEvent(new Event('input')); caja.focus();
    });
    mirar();
  });
})();
"""


JS_BUSCAR = """
(function () {
  // Filtra en el navegador, mientras se escribe, por artista (sin tildes ni mayúsculas).
  // Se guarda en sessionStorage para que no se pierda al recargar (p. ej. al acabar una actualización).
  var caja = document.getElementById('buscar-artista');
  var discos = document.querySelectorAll('section.disco');
  var nada = document.getElementById('buscar-nada');
  function norm(t) {
    return t.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
            .replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').trim();
  }
  function filtrar() {
    var q = norm(caja.value), n = 0;
    sessionStorage.setItem('buscar-artista', caja.value);
    discos.forEach(function (d) {
      var ver = !q || (' ' + d.dataset.artista).indexOf(' ' + q) >= 0;   // desde el principio de una palabra
      d.hidden = !ver; if (ver) n++;
    });
    nada.hidden = !(q && n === 0);
  }
  caja.addEventListener('input', filtrar);
  caja.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { caja.value = ''; caja.dispatchEvent(new Event('input')); }
  });
  caja.value = sessionStorage.getItem('buscar-artista') || '';
  filtrar();
})();
"""


JS_PROGRESO = """
(function () {
  var txt = document.getElementById('progreso-txt'), barra = document.getElementById('progreso-barra');
  var detalle = document.getElementById('progreso-detalle'), reloj = document.getElementById('progreso-tiempo');
  var t0 = null, huella = null, cargada = Date.now();
  function puedeRecargar() {  // no interrumpir si se está escribiendo o hay un desplegable abierto
    var a = document.activeElement;
    return Date.now() - cargada > 4000 && !document.querySelector('details[open]')
           && !(a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  }
  function dos(n) { return (n < 10 ? '0' : '') + n; }
  function formato(s) {
    s = Math.max(0, Math.floor(s));
    return s >= 3600 ? Math.floor(s / 3600) + ':' + dos(Math.floor(s % 3600 / 60)) + ':' + dos(s % 60)
                     : Math.floor(s / 60) + ':' + dos(s % 60);
  }
  setInterval(function () { if (t0 !== null) reloj.textContent = '⏱ ' + formato((Date.now() - t0) / 1000); }, 1000);
  function mirar() {
    fetch('/estado', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (e) {
      if (!e.en_curso) {
        // Terminado: recargar para ver los precios nuevos (y los errores, si los hubo)
        // Los errores se quedan hasta cerrarlos; el aviso de discos apartados se va solo.
        var q = [];
        if (e.errores.length) q.push('msg=' + encodeURIComponent(e.errores.join('\\n')));
        if (e.apartados.length)
          q.push('aviso=' + encodeURIComponent('Sin ningún resultado; pasa a «Discos sin resultado»: '
                                               + e.apartados.join(', ')));
        location.href = '/' + (q.length ? '?' + q.join('&') : '');
        return;
      }
      if (e.huella) {  // han llegado resultados de alguna tienda: se enseñan sin esperar al final
        var h = e.huella.join('|');
        if (huella === null) huella = h;
        else if (h !== huella && puedeRecargar()) { location.reload(); return; }
      }
      // Dos líneas: arriba, lo que se busca, entero y sin recortar; debajo, en
      // pequeño, la tienda, la cuenta y la cola (el reloj va aparte, a la derecha).
      var accion = e.rastreando ? 'Buscando' : 'Actualizando';
      var cuenta = e.total > 1 ? e.hechos + ' de ' + e.total : '';
      var t1, meta;
      if (e.tienda_actual) {   // un disco, tienda a tienda
        t1 = accion + (e.actual ? ' ' + e.actual : '') + '…';
        meta = [e.tienda_actual];
      } else if (e.inventarios === 'comprobar') {
        t1 = 'Comprobando el tamaño de los vendedores de Discogs…';
        meta = e.solo_tiendas ? [e.solo_tiendas] : [];
      } else if (e.inventarios) {
        t1 = 'Renovando los inventarios de Discogs…';
        meta = e.solo_tiendas ? [e.solo_tiendas] : [];
      } else if (e.solo_tiendas) {   // tiendas recién añadidas: todos los discos en ellas
        t1 = 'Buscando en tiendas nuevas (' + e.solo_tiendas + ')…';
        meta = e.actual ? [e.actual] : [];
      } else if (e.actual) {   // todos los discos, uno a uno
        t1 = accion + ' ' + e.actual + '…';
        meta = [];
      } else {
        t1 = accion + '…';
        meta = [];
      }
      if (cuenta) meta.push(cuenta);
      if (e.pendientes) meta.push('y ' + e.pendientes + ' más en cola');
      txt.textContent = t1;
      detalle.textContent = meta.join(' · ');
      var b = document.querySelector('.acciones .parar');   // botón Parar (solo en la página principal)
      if (b) { b.disabled = e.parando; b.textContent = e.parando ? 'Parando…' : 'Parar'; }
      if (e.transcurrido !== null) { t0 = Date.now() - e.transcurrido * 1000; reloj.textContent = '⏱ ' + formato(e.transcurrido); }
      barra.style.width = (e.total ? Math.round(100 * e.hechos / e.total) : 0) + '%';
      setTimeout(mirar, 1500);
    }).catch(function () { setTimeout(mirar, 3000); });
  }
  mirar();
})();
"""


JS_TIENDAS = """
(function () {
  // La hoja de tiendas: buscador, orden (Resultados / Nombre), filtro «solo con
  // resultados», un único par «Todas · Ninguna» y cierre con el ✕, con Esc o
  // pulsando el fondo. Filtrar y ordenar es en el navegador, con el nombre
  // normalizado (data-nombre) y los aciertos (data-hits) que trae cada fila.
  var det = document.querySelector('.buscar-en');
  if (!det) return;
  var form = det.querySelector('form');
  var cont = form.querySelector('.filas-tiendas'), vacio = form.querySelector('.vacio-t');
  var cuantas = form.querySelector('.cuantas'), marcadas = form.querySelector('.marcadas');
  var caja = form.querySelector('.hoja-buscar input'), limpiar = form.querySelector('.hoja-buscar .limpiar');
  var filas = [].map.call(cont.querySelectorAll('label'), function (l) {
    return { l: l, c: l.querySelector('input'), nombre: l.dataset.nombre,
             hits: parseInt(l.dataset.hits, 10) || 0 };
  });
  var total = filas.length, estado = { orden: 'hits', solo: false, q: '' };

  function norm(t) { return t.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, ''); }
  function seVe(f) {
    return !(estado.solo && !f.hits) && !(estado.q && f.nombre.indexOf(estado.q) === -1);
  }
  function porNombre(a, b) { return a.nombre < b.nombre ? -1 : a.nombre > b.nombre ? 1 : 0; }
  function pintar() {
    var visibles = filas.filter(seVe);
    visibles.sort(estado.orden === 'nombre' ? porNombre
      : function (a, b) { return b.hits - a.hits || porNombre(a, b); });
    visibles.forEach(function (f) { cont.appendChild(f.l); });   // las visibles, reordenadas arriba
    filas.forEach(function (f) { f.l.hidden = !seVe(f); });
    vacio.hidden = visibles.length > 0;
    cuantas.textContent = visibles.length === total ? total + ' tiendas'
                                                    : visibles.length + ' de ' + total + ' tiendas';
    limpiar.hidden = !estado.q;
  }
  function cuentaMarcadas() {
    var n = filas.reduce(function (s, f) { return s + (f.c.checked ? 1 : 0); }, 0);
    marcadas.textContent = n === total ? String(n) : n + '/' + total;
  }
  // «Todas» y «Ninguna» solo tocan lo que se ve en ese momento: si un filtro (el
  // buscador o «solo con resultados») esconde filas, esas quedan como estaban.
  function marcarVisibles(marca) {
    filas.forEach(function (f) { if (!f.l.hidden) f.c.checked = marca; });
    cuentaMarcadas();
  }

  caja.addEventListener('input', function () { estado.q = norm(caja.value.trim()); pintar(); });
  limpiar.addEventListener('click', function () { caja.value = ''; estado.q = ''; pintar(); caja.focus(); });
  form.querySelectorAll('.hoja-controles .seg.mini button').forEach(function (b) {
    b.addEventListener('click', function () {
      estado.orden = b.dataset.orden;
      form.querySelectorAll('.hoja-controles .seg.mini button')
          .forEach(function (o) { o.classList.toggle('activo', o === b); });
      pintar();
    });
  });
  form.querySelector('.solo input').addEventListener('change', function () { estado.solo = this.checked; pintar(); });
  form.querySelector('.b-todas').addEventListener('click', function () { marcarVisibles(true); });
  form.querySelector('.b-ninguna').addEventListener('click', function () { marcarVisibles(false); });
  cont.addEventListener('change', function (e) { if (e.target.name === 'tienda') cuentaMarcadas(); });
  form.querySelector('.cerrar').addEventListener('click', function () { det.open = false; });
  det.addEventListener('click', function (e) { if (det.open && e.target === det) det.open = false; });  // el fondo
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') det.open = false; });
  pintar();
  cuentaMarcadas();
})();
"""


# Clave corta de cada tienda para la URL y la cookie: "Disco 100" -> "disco-100"
CLAVES_TIENDA = {normalizar(t.NOMBRE).replace(" ", "-"): t.NOMBRE for t in TIENDAS}
CLAVE_DE = {v: k for k, v in CLAVES_TIENDA.items()}
# Vendedores de Discogs (el resto son tiendas con web propia)
DE_DISCOGS = {v.NOMBRE for v in vars(_discogs).values() if isinstance(v, _discogs.TiendaDiscogs)}

# Opciones de vista: se guardan en cookies; el primer valor es el de por defecto.
PREFERENCIAS = {
    "agotados": ("0", "1"),                  # mostrar ediciones agotadas (y los discos sin stock)
    "orden": ("artista", "barato", "caro"),
    "tienda": ("todas", *CLAVES_TIENDA),     # ver solo lo de una tienda
}
ORDENES = {"artista": "Artista", "barato": "Más barato", "caro": "Más caro"}


def leer_preferencias(cabecera_cookie):
    galleta = SimpleCookie()
    try:
        galleta.load(cabecera_cookie or "")
    except Exception:
        pass
    return {k: (galleta[k].value if k in galleta and galleta[k].value in v else v[0])
            for k, v in PREFERENCIAS.items()}


def ordenar(filas, orden):
    """filas: lista de (disco, ediciones visibles, mejor visible). Los discos sin precio van al final."""
    por_artista = lambda f: (f[0]["artista"].casefold(), f[0]["titulo"].casefold())
    filas = sorted(filas, key=por_artista)
    if orden in ("barato", "caro"):
        signo = 1 if orden == "barato" else -1
        filas.sort(key=lambda f: (f[2] is None, signo * (f[2] or {"precio": 0})["precio"]))
    return filas


def enlace_tienda(nombre):
    """Nombre de tienda que, al pulsarlo, filtra la lista por esa tienda."""
    clave = CLAVE_DE.get(nombre)
    marca = "<span class='origen' title='Vendedor de Discogs'>Discogs</span>" if nombre in DE_DISCOGS else ""
    if not clave:
        return escape(nombre) + marca
    return (f"<a class='tienda' href='/?tienda={clave}' title='Ver solo los discos de {escape(nombre)}'>"
            f"{escape(nombre)}</a>{marca}")


def enlace_rym(artista, enlaces):
    """El nombre del artista, enlazado a su página de Rate Your Music; mientras no se
    sepa cuál es (o si MusicBrainz no la tiene), a la búsqueda de artistas de RYM."""
    url = enlaces.get(normalizar(artista), (None, None))[0]
    aviso = "Ver el artista en Rate Your Music"
    if not url:
        url = "https://rateyourmusic.com/search?" + urllib.parse.urlencode({"searchterm": artista, "searchtype": "a"})
        aviso = "Buscar el artista en Rate Your Music"
    return f"<a class='rym' href='{escape(url)}' target='_blank' rel='noopener' title='{aviso}'>{escape(artista)}</a>"


def mercado_discogs(d):
    """El enlace al mercado de Discogs de un álbum, para la portada y para los
    discos de «Discos sin resultado» (lo averigua web.resolver_discogs, una
    petición por disco en segundo plano): si la edición pertenece a un master,
    el mercado del álbum, las copias en CD a la venta de todas sus ediciones,
    ordenadas de más barata a más cara; si la edición no tiene master (muchas
    sueltas no lo tienen), el mercado de esa edición; mientras no se sepa nada,
    la búsqueda del álbum en CD, que también da con él. Devuelve (url, aviso),
    con el aviso para el tooltip del enlace."""
    if d["id_master"]:
        return (f"https://www.discogs.com/shop/list?master={d['id_master']}"
                "&sort=price&sortOrder=ascending&formatName=CD",
                "Copias en CD a la venta en Discogs")
    if d["id_release"]:
        return (f"https://www.discogs.com/sell/release/{d['id_release']}",
                "Copias a la venta en Discogs")
    q = urllib.parse.quote(f"{d['artista']} {d['titulo']}")
    return (f"https://www.discogs.com/search/?q={q}&type=release&format=CD",
            "Ver este disco en Discogs")


MAX_TIENDAS_VISTA = 5   # ofertas que se ven de cada disco antes de pulsar «Ver N más»

# Lo que Discogs pone detrás del soporte («CD, Album, RE, Promo») y cambia lo que se compra
_RASGOS = {"promo", "single", "maxi", "ep", "mini", "unofficial"}


def etiquetas_formato(formato):
    """Lo que el formato de una oferta añade a «CD», en etiquetas cortas; con un CD normal, ninguna.
    «CD, Album, Promo · NM or M-» -> ['Promo', 'NM or M-']; «2xCD» -> ['2xCD'];
    «CD (disco M, funda M)» -> ['disco M, funda M']; «3xCD + DVD + Box» -> ['3xCD + DVD + Box']."""
    soporte, *estado = [p.strip() for p in (formato or "").split(" · ")]
    nota = re.search(r"\s*\(([^()]*)\)\s*$", soporte)   # «(2ª mano)», «(preventa)»…
    if nota:
        soporte = soporte[:nota.start()]
    soporte, *rasgos = [p.strip() for p in soporte.split(",")]
    etiquetas = [] if soporte.upper() in ("", "CD") else [soporte]
    etiquetas += [r for r in rasgos if r.lower() in _RASGOS]
    return etiquetas + [e for e in ([nota[1].strip()] if nota else []) + estado if e]


def celda_edicion(o):
    """Nombre de la edición (enlace a la tienda) y, detrás, solo lo que la distingue de un CD normal:
    formato, estado, agotado y copias. El formato completo y el sello van en el tooltip."""
    completo = " · ".join(p for p in (o["formato"], o["sello"]) if p)
    aviso = f" title='{escape(completo)}'" if completo else ""
    etiquetas = "".join(f" <span class='fmt'>{escape(e)}</span>" for e in etiquetas_formato(o["formato"]))
    stock = "" if o["en_stock"] else " <span class='chip obj'>agotado</span>"
    copias = (f" <span class='copias' title='Hay más ejemplares de este disco en la tienda; se muestra el más barato'>"
              f"×{o['copias']}</span>") if o.get("copias", 1) > 1 else ""
    return (f"<td class='edicion'{aviso}><a href='{escape(o['url'])}' target='_blank' rel='noopener'>{escape(o['nombre'])}</a>"
            f"{etiquetas}{stock}{copias}</td>")


def encontrados_por_tienda(discos):
    """Cuántos discos tiene cada tienda ahora mismo: con alguna edición en stock (sin contar las descartadas)."""
    cuenta = {}
    for d in discos:
        for nombre in {o["tienda"] for o in d["ofertas"] if o["en_stock"]}:
            cuenta[nombre] = cuenta.get(nombre, 0) + 1
    return cuenta


def panel_tiendas(apagadas, encontrados=None, total=0):
    """Hoja lateral para elegir en qué tiendas buscar: buscador, orden «Resultados»
    (las tiendas con ofertas, arriba) o «Nombre», filtro «solo con resultados» y un
    único par «Todas · Ninguna» en la cabecera de la lista (el script de la hoja hace
    que solo toquen las filas que se ven). Con encontrados (tienda -> discos que tiene
    en stock) y total (discos que se siguen), cada tienda enseña «2/6»: 2 de los 6
    discos están ahí; es también el criterio del orden inicial, y va en data-hits
    junto al nombre normalizado en data-nombre para que el script filtre y ordene."""
    total_tiendas = len(CLAVE_DE)

    def aciertos(nombre):
        # Las tiendas apagadas no llevan cuenta (su resultado ya no significa nada),
        # igual que en el desplegable de antes; para el orden cuentan como 0.
        if encontrados is None or not total or nombre in apagadas:
            return 0
        return encontrados.get(nombre, 0)

    def fila(nombre):
        k = aciertos(nombre)
        con_cuenta = encontrados is not None and bool(total) and nombre not in apagadas
        ciudad = f" <span class='ciudad'>({escape(CIUDADES[nombre])})</span>" if nombre in CIUDADES else ""
        web_t = (f" <a class='web' href='{escape(WEBS[nombre])}' target='_blank' rel='noopener' "
                 f"title='Abrir la web de {escape(nombre)}'>↗</a>" if nombre in WEBS else "")
        origen = ("<span class='origen' title='Vendedor de Discogs'>Discogs</span>"
                  if nombre in DE_DISCOGS else "")
        # Con algún disco, la cuenta es un enlace: cierra la hoja y enseña solo los de esa tienda
        cuenta = ""
        if con_cuenta and k:
            cuenta = (f"<a class='cuenta hay' href='/?tienda={CLAVE_DE[nombre]}' title='Ver solo los discos de {escape(nombre)}: "
                      f"{k} de los {total} que sigues están ahora en stock'>{k}/{total}</a>")
        elif con_cuenta:
            cuenta = f"<span class='cuenta' title='Ninguno de los discos que sigues está ahora en stock en esta tienda'>0/{total}</span>"
        return (f"<label data-nombre='{escape(normalizar(nombre))}' data-hits='{k}'>"
                f"<input type='checkbox' name='tienda' value='{CLAVE_DE[nombre]}'"
                f"{'' if nombre in apagadas else ' checked'}>"
                f"<span class='nombre-t'>{escape(nombre)}{origen}</span>{ciudad}{web_t}{cuenta}</label>")

    nombres = sorted(CLAVE_DE, key=lambda nombre: (-aciertos(nombre), normalizar(nombre)))
    marcadas = sum(1 for nombre in CLAVE_DE if nombre not in apagadas)
    cuenta_cab = str(marcadas) if marcadas == total_tiendas else f"{marcadas}/{total_tiendas}"
    n = len(TIENDAS) - len(apagadas)
    # El desplegable sigue siendo un botón de verdad: icono, «Tiendas», cuántas se
    # buscan (con algunas apagadas, «n/M») y el chevron, que gira al abrirse. Al
    # abrirse, la lista pasa a ser una hoja lateral (CSS fijo a la derecha, con fondo).
    etiqueta = str(n) if n == len(TIENDAS) else f"{n}/{len(TIENDAS)}"
    return (f"<details class='buscar-en'><summary class='boton-tiendas' title='Elegir en qué tiendas buscar: "
            f"se buscan {n} de las {len(TIENDAS)} tiendas'><span class='icono'>{ICONO_TIENDA}</span>"
            f"<span class='txt'>Tiendas</span><span class='cuenta-tiendas'>{etiqueta}</span>"
            f"<span class='chev'>{CHEVRON_ABAJO}</span></summary>"
            "<form method='post' action='/tiendas'>"
            "<div class='hoja-cab'><span class='titulo'><span class='icono'>" + ICONO_TIENDA + "</span>"
            f"Tiendas<span class='marcadas cuenta-tiendas' title='Casillas marcadas de las {total_tiendas} "
            f"tiendas de la lista'>{cuenta_cab}</span></span>"
            "<button type='button' class='cerrar' title='Cerrar (Esc)'>✕</button></div>"
            "<div class='hoja-buscar'><span class='lupa'>" + ICONO_LUPA + "</span>"
            "<input type='search' placeholder='Buscar tienda…' autocomplete='off' aria-label='Buscar tienda'>"
            "<button type='button' class='limpiar' title='Quitar el filtro' hidden>✕</button></div>"
            "<div class='hoja-controles'><div class='seg mini' role='group' aria-label='Orden de la lista'>"
            "<button type='button' data-orden='hits' class='activo'>Resultados</button>"
            "<button type='button' data-orden='nombre'>Nombre</button></div>"
            "<label class='solo'><input type='checkbox'> Solo con resultados</label></div>"
            "<div class='hoja-lista-cab'><span class='cuantas'>" + f"{total_tiendas} tiendas" + "</span>"
            + ("<span class='leyenda'><span aria-hidden='true'>◉</span> vendedor de Discogs</span>"
               if DE_DISCOGS & CLAVE_DE.keys() else "") +
            "<span class='links'><button type='button' class='link b-todas'>Todas</button>"
            "<button type='button' class='link b-ninguna'>Ninguna</button></span></div>"
            f"<div class='filas-tiendas'>{''.join(fila(nombre) for nombre in nombres)}"
            "<p class='vacio-t' hidden>Ninguna tienda coincide con el filtro.</p></div>"
            "<div class='pie-tiendas'><span>Las tiendas desmarcadas no se buscan y sus resultados no se muestran. "
            "Al volver a marcar una, se busca en ella enseguida.</span>"
            "<button class='primario'>Guardar</button></div></form></details>")


def aviso_tienda(nombre, n_discos):
    """Encima de la lista cuando está filtrada por una tienda. El filtro se recuerda (cookie),
    así que tiene que verse que está puesto y poder quitarse."""
    marca = "<span class='origen' title='Vendedor de Discogs'>Discogs</span>" if nombre in DE_DISCOGS else ""
    return (f"<div class='solo-tienda'><span>Solo <b>{escape(nombre)}</b>{marca} · {n_discos} disco{'' if n_discos == 1 else 's'}</span>"
            "<a href='/?tienda=todas' title='Quitar el filtro y ver los discos de todas las tiendas'>✕ Ver todas</a></div>")


def barra_vista(prefs, n_agotados, mostrados="", n_sin_resultado=0):
    """La barra sobre la lista: el orden como control segmentado y, a la derecha, la
    cuenta, los chips de «Agotados» y «Sin resultado» y el conmutador de vista."""
    orden = " ".join(
        f"<span class='activo' aria-current='true'>{t}</span>" if prefs["orden"] == k
        else f"<a href='/?orden={k}'>{t}</a>"
        for k, t in ORDENES.items())
    if prefs["agotados"] == "1":
        agotados = ("<a class='chip-f encendida' href='/?agotados=0' title='Se están enseñando las ediciones "
                    "agotadas; pulsar para ocultarlas'>Agotados "
                    f"<span class='badge'>{n_agotados}</span></a>")
    elif n_agotados:
        agotados = (f"<a class='chip-f' href='/?agotados=1' title='Enseñar también los {n_agotados} discos "
                    f"con alguna edición agotada'>Agotados <span class='badge'>{n_agotados}</span></a>")
    else:
        agotados = ("<span class='chip-f apagada' title='Ninguna edición agotada ahora mismo'>"
                    "Agotados <span class='badge'>0</span></span>")
    sin_res = (f"<a class='chip-f' href='#sin-resultados' title='Ir a los discos sin resultado: {n_sin_resultado} que no se encontraron en ninguna tienda' "
               f"onclick=\"document.getElementById('sin-resultados').open=true\">"
               f"<span class='t-larga'>Sin resultado</span><span class='t-corta'>Sin res.</span> "
               f"<span class='badge'>{n_sin_resultado}</span><span class='flecha'>{FLECHA_ABAJO}</span></a>") if n_sin_resultado else ""
    # Conmutador con las dos vistas a la vista: la marcada es la que está puesta (la recuerda el navegador)
    vista = ("<div class='seg mini' role='group' aria-label='Vista de la lista'>"
             "<button type='button' id='ver-detalle' class='activo' aria-pressed='true' onclick='fijarVista(false)' "
             "title='Vista detallada: la tabla de tiendas de cada disco'>" + ICONO_DETALLE + "</button>"
             "<button type='button' id='ver-compacto' aria-pressed='false' onclick='fijarVista(true)' "
             "title='Vista compacta: solo la cabecera de cada disco'>" + ICONO_COMPACTO + "</button></div>")
    return (f"<nav class='vista'><div class='seg' role='group' aria-label='Orden de la lista'>{orden}</div>"
            f"<div class='filtros'><span class='n'>{mostrados}</span>{agotados}{sin_res}{vista}</div></nav>")


def lista_sin_resultados(con):
    """Discos apartados porque al buscarlos no salió nada: se pueden volver a añadir."""
    filas = db.discos_sin_resultados(con)
    if not filas:
        return ""
    h = [f"<details class='sin-res' id='sin-resultados'><summary>Discos sin resultado <span class='badge'>{len(filas)}</span></summary>"
         "<p class='nota'>No se encontraron en CD en ninguna tienda y ya no se buscan al actualizar. "
         "Al volver a añadir uno se busca otra vez; si sigue sin salir nada, vuelve aquí.</p><ul>"]
    for d in filas:
        # El nombre del disco lleva al mismo sitio que las portadas de la lista:
        # el mercado de CD del álbum en Discogs (o la búsqueda, si falta el master;
        # ver mercado_discogs). Sin ofertas no hay precio que sea enlace, así que
        # aquí es el único camino de compra que tiene el disco.
        url_d, aviso_d = mercado_discogs(d)
        h.append(f"<li><span><a class='album' href='{escape(url_d)}' target='_blank' rel='noopener' "
                 f"title='{aviso_d}' aria-label='{aviso_d}'><span class='art'>{escape(d['artista'])}</span> "
                 f"<span class='tit'>– {escape(d['titulo'])}</span></a> "
                 f"<span class='fecha'>· {escape(d['sin_resultados'][:10])}</span></span>"
                 f"<form method='post' action='/reactivar'><input type='hidden' name='id' value='{d['id']}'>"
                 "<button class='link' title='Volver a la lista y buscarlo otra vez'>Volver a añadir</button></form>"
                 f"<form method='post' action='/borrar' onsubmit=\"return confirm('¿Borrarlo también de aquí?')\">"
                 f"<input type='hidden' name='id' value='{d['id']}'><button class='link' title='Borrar' aria-label='Borrar'>✕</button></form></li>")
    h.append("</ul>")
    if len(filas) > 1:
        h.append("<div class='todos'><form method='post' action='/reactivar'>"
                 "<button class='link'>Volver a añadir todos</button></form> · "
                 f"<form method='post' action='/borrar_sin_resultados' onsubmit=\"return confirm("
                 f"'¿Borrar los {len(filas)} discos de esta lista? No se puede deshacer.')\">"
                 "<button class='link'>Borrar todos</button></form></div>")
    h.append("</details>")
    return "".join(h)


def recuperar(d):
    """Aviso de ediciones descartadas en un disco, con botón para volver a mostrarlas."""
    n = d["descartadas"]
    if not n:
        return ""
    return (f"<form class='descartadas' method='post' action='/recuperar'>"
            f"<input type='hidden' name='id' value='{d['id']}'>"
            f"{n} {'edición descartada' if n == 1 else 'ediciones descartadas'} · "
            f"<button class='link'>Volver a mostrar</button></form>")


def caja_mensaje(texto, param, segundos=0):
    """Aviso arriba con ✕ para cerrarlo. Al cerrarlo se quita también ?<param>= de la
    dirección, para que no vuelva al recargar. Con segundos, se cierra solo."""
    cerrar = ("var c=this.closest('.msg');c.remove();var u=new window.URL(location.href);"
              f"u.searchParams.delete('{param}');history.replaceState(null,'',u.pathname+u.search+u.hash)")
    h = (f"<div class='msg'><span>{escape(texto)}</span>"
         f"<button type='button' class='cerrar' title='Cerrar' aria-label='Cerrar' onclick=\"{cerrar}\">✕</button></div>")
    if segundos:
        h += ("<script>(function(b){setTimeout(function(){var c=b.closest('.msg');c.classList.add('fuera');"
              f"setTimeout(function(){{if(c.isConnected)b.click();}},400);}},{segundos * 1000});}})"
              "(document.currentScript.previousElementSibling.querySelector('.cerrar'));</script>")
    return h


MAX_CAMBIOS_LISTA = 12   # cambios que se enseñan en la lista; el resto se cuenta al final

DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def cuando_txt(fecha):
    """'2026-12-24T21:14:00' -> 'ayer a las 21:14' (o 'hoy', el día de la semana,
    o la fecha, según lo lejos que quede)."""
    d = datetime.fromisoformat(fecha)
    hora = d.strftime("%H:%M")
    dias = (datetime.now().date() - d.date()).days
    if dias <= 0:
        return f"hoy a las {hora}"
    if dias == 1:
        return f"ayer a las {hora}"
    if dias <= 6:
        return f"el {DIAS_SEMANA[d.weekday()]} a las {hora}"
    fecha_corta = f"{d.day}/{d.month}" + (f"/{d.year}" if d.year != datetime.now().year else "")
    return f"el {fecha_corta} a las {hora}"


def cambios_desde(con, corte):
    """Lo que ha cambiado desde la fecha indicada (p. ej. la última visita), comparando
    lo que se ve de cada disco (su mejor precio con stock ahora mismo, o que está
    agotado) con lo que había entonces. Para ello usa el historial de precios, que
    guarda un punto cada vez que cambia el precio o el stock de una edición.

    Devuelve un dict con:
      cambios: lista de (disco, clase, mejor_antes, mejor_ahora); la clase es «barato»,
        «vuelve», «agotado» o «caro»; mejor_antes es el mejor precio con stock que
        había, y mejor_ahora una tupla (precio, tienda, url).
      nuevas: lista de (disco, tienda, precio, url) de las ediciones que han aparecido
        desde entonces (con stock).

    No cuentan las ediciones descartadas ni las tiendas apagadas, ni los discos
    añadidos dentro del periodo (los resultados de su primera búsqueda no son
    «cambios»), ni una edición nueva que ya salga agotada."""
    apagadas = db.tiendas_apagadas(con)
    discos = {d["id"]: d for d in con.execute(
        "SELECT id, artista, titulo, creado FROM discos WHERE sin_resultados IS NULL")}
    # De cada oferta: su primera fila de precios (para saber si es nueva), la última
    # anterior al corte (lo que se sabía entonces) y la última (lo que hay ahora).
    ofertas = {}
    for r in con.execute(
            "SELECT o.id AS oid, o.disco_id, o.tienda, o.url, o.descartada, p.fecha, p.precio, p.en_stock "
            "FROM ofertas o JOIN precios p ON p.oferta_id = o.id ORDER BY o.id, p.fecha, p.rowid"):
        e = ofertas.get(r["oid"])
        if e is None:
            ofertas[r["oid"]] = e = {"disco_id": r["disco_id"], "tienda": r["tienda"], "url": r["url"],
                                     "descartada": r["descartada"], "primera": r["fecha"],
                                     "antes": None, "ahora": None}
        if r["fecha"] < corte:
            e["antes"] = (r["precio"], r["en_stock"])
        e["ahora"] = (r["precio"], r["en_stock"])
    por_disco = {}
    for e in ofertas.values():
        if not e["descartada"] and e["tienda"] not in apagadas and e["disco_id"] in discos:
            por_disco.setdefault(e["disco_id"], []).append(e)

    cambios, nuevas = [], []
    for disco_id, lote in por_disco.items():
        disco = discos[disco_id]
        if disco["creado"] >= corte:
            continue
        en_stock_antes = [e["antes"][0] for e in lote if e["antes"] and e["antes"][1]]
        agotadas_conocidas = any(e["antes"] and not e["antes"][1] for e in lote)
        en_stock_ahora = [(e["ahora"][0], e["tienda"], e["url"]) for e in lote if e["ahora"][1]]
        mejor_antes = min(en_stock_antes) if en_stock_antes else None
        mejor_ahora = min(en_stock_ahora) if en_stock_ahora else None
        if mejor_ahora is not None and mejor_antes is None and agotadas_conocidas:
            # Vuelve a tener stock solo si antes se sabía que estaba agotado: si las
            # ediciones son nuevas (primera búsqueda), aparecer no es «volver».
            cambios.append((disco, "vuelve", None, mejor_ahora))
        elif mejor_ahora is None and mejor_antes is not None:
            cambios.append((disco, "agotado", mejor_antes, None))
        elif mejor_antes is not None and mejor_ahora[0] != mejor_antes:
            cambios.append((disco, "barato" if mejor_ahora[0] < mejor_antes else "caro",
                            mejor_antes, mejor_ahora))
        for e in lote:
            if e["primera"] >= corte and e["ahora"][1]:
                nuevas.append((disco, e["tienda"], e["ahora"][0], e["url"]))
    orden = {"barato": 0, "vuelve": 1, "agotado": 2, "caro": 3}
    cambios.sort(key=lambda c: (orden[c[1]], c[0]["artista"].casefold(), c[0]["titulo"].casefold()))
    nuevas.sort(key=lambda n: (n[0]["artista"].casefold(), n[0]["titulo"].casefold(), n[1]))
    return {"cambios": cambios, "nuevas": nuevas}


def _cuenta(n, uno, varios):
    """1 -> '1 disco más barato'; 3 -> '3 discos más baratos'."""
    return f"{n} {uno}" if n == 1 else f"{n} {varios}"


def resumen_cambios(c):
    """«2 discos más baratos, 1 edición nueva», a partir de lo que da cambios_desde."""
    n = {clase: sum(1 for x in c["cambios"] if x[1] == clase)
         for clase in ("barato", "vuelve", "agotado", "caro")}
    partes = []
    if n["barato"]:
        partes.append(_cuenta(n["barato"], "disco más barato", "discos más baratos"))
    if n["vuelve"]:
        partes.append(_cuenta(n["vuelve"], "disco vuelve a tener stock", "discos vuelven a tener stock"))
    if n["agotado"]:
        partes.append(_cuenta(n["agotado"], "disco se ha agotado", "discos se han agotado"))
    if n["caro"]:
        partes.append(_cuenta(n["caro"], "disco más caro", "discos más caros"))
    if c["nuevas"]:
        partes.append(_cuenta(len(c["nuevas"]), "edición nueva", "ediciones nuevas"))
    return ", ".join(partes)


def caja_cambios(con, visita=None):
    """La línea de «qué ha cambiado» encima de la lista: lo ocurrido desde la última
    vez que se abrió la página (que se recuerda en la cookie «visita»; sin ella, p. ej.
    la primera vez, se compara con el principio del día). El detalle va en un
    desplegable, con un enlace a cada disco. Sin cambios, no se pinta nada."""
    corte, primera = None, True
    if visita:
        try:
            d = datetime.fromisoformat(visita)
        except ValueError:
            d = None
        if d is not None:
            # Una visita muy antigua (unas vacaciones largas) no puede comparar contra
            # más atrás de tres meses, para que la línea y su lista no se hagan eternas.
            corte = max(d, datetime.now() - timedelta(days=90)).isoformat(timespec="seconds")
            primera = False
    if primera:
        corte = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    c = cambios_desde(con, corte)
    if not c["cambios"] and not c["nuevas"]:
        return ""
    inicio = "Cambios de hoy: " if primera else f"Cambios desde tu última visita ({cuando_txt(corte)}): "
    items = []
    for disco, clase, antes, ahora in c["cambios"]:
        nombre = f"{disco['artista']} – {disco['titulo']}"
        enlace = f"<a href='#d{disco['id']}'>{escape(nombre)}</a>"
        if clase in ("barato", "caro"):
            items.append(f"{enlace}: de {euros(antes)} a {euros(ahora[0])} en {enlace_tienda(ahora[1])}")
        elif clase == "vuelve":
            items.append(f"{enlace}: vuelve a tener stock desde {euros(ahora[0])} en {enlace_tienda(ahora[1])}")
        else:
            items.append(f"{enlace}: se ha agotado")
    for disco, tienda, precio, _ in c["nuevas"]:
        nombre = f"{disco['artista']} – {disco['titulo']}"
        items.append(f"<a href='#d{disco['id']}'>{escape(nombre)}</a>: edición nueva en "
                     f"{enlace_tienda(tienda)} ({euros(precio)})")
    if len(items) > MAX_CAMBIOS_LISTA:
        sobran = len(items) - MAX_CAMBIOS_LISTA
        items = items[:MAX_CAMBIOS_LISTA] + [f"… y {sobran} cambio{'s' if sobran != 1 else ''} más."]
    lista = "".join(f"<li>{i}</li>" for i in items)
    return (f"<div class='cambios'><p>{escape(inicio)}{escape(resumen_cambios(c))}.</p>"
            f"<details><summary>Ver la lista de cambios</summary><ul>{lista}</ul></details></div>")


APARTADOS_MENSAJE = (("barato", "📉 Más baratos"), ("vuelve", "🔄 Vuelven a tener stock"), ("agotado", "❌ Agotados"),
                     ("caro", "📈 Más caros"))


def mensaje_cambios(c, corte):
    """Los cambios (de cambios_desde) para Telegram: las mismas cuentas que la caja de la web y la
    lista entera, por apartados. Cada disco enlaza con la oferta en su tienda. Devuelve las líneas."""
    def nombre(disco, url=""):
        texto = escape(f"{disco['artista']} – {disco['titulo']}")
        return f'<a href="{escape(url)}">{texto}</a>' if url.startswith(("http://", "https://")) else f"<b>{texto}</b>"

    titulo = f"💿 <b>CD Tracker</b> · cambios desde {cuando_txt(corte)}"
    if not c["cambios"] and not c["nuevas"]:
        return [titulo, "", "Sin cambios."]
    lineas = [titulo, resumen_cambios(c) + "."]
    for clase, apartado in APARTADOS_MENSAJE:
        lote = [x for x in c["cambios"] if x[1] == clase]
        if lote:
            lineas += ["", f"<b>{apartado}</b>"]
        for disco, _, antes, ahora in lote:
            if clase == "agotado":
                lineas.append(f"• {nombre(disco)} (costaba {euros(antes)})")
            elif clase == "vuelve":
                lineas.append(f"• {nombre(disco, ahora[2])}: desde {euros(ahora[0])} en {escape(ahora[1])}")
            else:
                lineas.append(f"• {nombre(disco, ahora[2])}: de {euros(antes)} a {euros(ahora[0])} en {escape(ahora[1])}")
    if c["nuevas"]:
        lineas += ["", "<b>🆕 Ediciones nuevas</b>"]
        lineas += [f"• {nombre(disco, url)}: {euros(precio)} en {escape(tienda)}" for disco, tienda, precio, url in c["nuevas"]]
    return lineas


def de_noche(ahora=None):
    """De 23:00 a 9:00 los mensajes llegan sin sonido: la actualización suele ser de madrugada."""
    hora = (ahora or datetime.now()).hour
    return hora >= 23 or hora < 9


def mandar_cambios():
    """El mensaje diario: lo que ha cambiado desde el anterior. Si no se puede enviar, no se da por
    contado y esos cambios van en el del día siguiente. Nunca lanza: lo que falle, al registro."""
    try:
        con = db.conectar()
        try:
            chat = telegram.enlazado(con)
            if not chat:
                return
            hasta = db.ahora()
            cambios = cambios_desde(con, chat["hasta"])
        finally:
            con.close()   # enviar puede tardar: que no quede la base abierta mientras
        telegram.enviar(chat["chat"], mensaje_cambios(cambios, chat["hasta"]), silencio=de_noche())
        con = db.conectar()
        try:
            telegram.apuntar_enviado(con, hasta)
        finally:
            con.close()
        registro.log.info("Cambios enviados por Telegram: %s", resumen_cambios(cambios) or "ninguno")
    except Exception as e:
        registro.log.warning("No se pudo enviar el mensaje de Telegram: %s. Sus cambios irán en el siguiente", e)


EJEMPLOS = (("Television", "Marquee Moon"), ("The Cure", "Disintegration"), ("Paco de Lucía", "Almoraima"))


def bienvenida(n_tiendas):
    """Lo que se ve sin ningún disco. Los ejemplos no añaden nada: rellenan el formulario de
    arriba y dejan el cursor en «Añadir», para que se vea cómo se hace."""
    ejemplos = "".join(
        f"<button type='button' data-artista='{escape(a)}' data-titulo='{escape(t)}' onclick='probarEjemplo(this)'>"
        f"{escape(a)} – {escape(t)}</button>" for a, t in EJEMPLOS)
    return (f"<section class='bienvenida'>{LOGO}<h2>Sigue tu primer disco</h2>"
            f"<p>Escribe arriba el artista y el título y pulsa «Añadir». CD Tracker lo busca en CD en "
            f"{n_tiendas} tiendas, te dice dónde está más barato y recuerda cómo cambia el precio.</p>"
            f"<p class='prueba'>¿Solo quieres probar? Empieza con uno de estos:</p><div class='ejemplos'>{ejemplos}</div></section>"
            "<script>function probarEjemplo(b){var f=document.querySelector(\".anadir form[action='/anadir']\");"
            "['artista','titulo'].forEach(function(n){var c=f.elements[n];c.value=b.dataset[n];c.dispatchEvent(new Event('input'));});"
            "f.querySelector('.primario').focus();}</script>")


def caja_rotas(con):
    """Aviso de las tiendas que parecen haberse roto (ver salud.py), con su web a mano para
    comprobarlo y «Entendido» para quitarlo. Con más de tres, plegado."""
    filas = []
    for r in salud.rotas(con):
        nombre, de_discogs = r["tienda"], r["tienda"] in DE_DISCOGS
        if r["fallidas"] >= salud.FALLIDAS_AVISO:
            texto = (f"no ha respondido con ninguno de tus discos en las {r['fallidas']} últimas actualizaciones. "
                     "El motivo está en el <a href='/registro'>Registro</a>.")
        else:
            texto = (f"encontraba {r['discos']} de tus discos y lleva {r['vacias']} actualizaciones sin encontrar ninguno "
                     f"(iba bien el {fecha_corta(r['fecha'])}). "
                     + ("Puede que haya retirado sus artículos de Discogs o esté de vacaciones." if de_discogs
                        else "Puede que haya cambiado su web y CD Tracker ya no sepa leerla."))
        ver = (f"<a href='{escape(WEBS[nombre])}' target='_blank' rel='noopener'>Abrir su web ↗</a>" if nombre in WEBS else "")
        filas.append(f"<div class='rota'><span><b>{escape(nombre)}</b> {texto}</span>{ver}"
                     f"<form method='post' action='/tienda_vista'><input type='hidden' name='tienda' value='{escape(nombre)}'>"
                     f"<button aria-label='Quitar el aviso de {escape(nombre)}'>Entendido</button></form></div>")
    if not filas:
        return ""
    if len(filas) > 3:
        return f"<details class='rotas'><summary>{len(filas)} tiendas han dejado de dar resultados</summary>{''.join(filas)}</details>"
    return f"<div class='rotas'>{''.join(filas)}</div>"


def pagina(con, mensaje="", prefs=None, aviso="", visita=None):
    prefs = prefs or leer_preferencias("")
    ver_agotados = prefs["agotados"] == "1"
    est = actualizador.estado()
    discos = datos(con)
    apagadas = db.tiendas_apagadas(con)
    sin_resultado = db.discos_sin_resultados(con)
    # Discos con alguna edición agotada (uno por disco, aunque tenga varias)
    n_agotados = sum(any(not o["en_stock"] for o in d["ofertas"]) for d in discos)
    # Las agotadas se siguen guardando (para saber cuándo vuelven), solo se ocultan.
    filas = [(d, d["ofertas"] if ver_agotados else [o for o in d["ofertas"] if o["en_stock"]]) for d in discos]
    # Con los agotados ocultos, también se ocultan los discos que se quedan sin nada
    # (todas sus ediciones agotadas). Los que aún no se han buscado se siguen viendo.
    if not ver_agotados:
        filas = [f for f in filas if f[1] or not f[0]["ofertas"]]
    encontrados = encontrados_por_tienda(discos)
    total = len(discos)   # los mismos que en «N en seguimiento»: sin contar los de «Sin resultado»
    tienda_elegida = CLAVES_TIENDA.get(prefs["tienda"])
    if tienda_elegida:
        # Solo las ediciones de esa tienda, y solo los discos que tienen alguna
        filas = [(d, [o for o in v if o["tienda"] == tienda_elegida]) for d, v in filas]
        filas = [f for f in filas if f[1]]
    # Mejor precio con stock entre lo que se ve (con filtro de tienda, el de esa tienda)
    filas = [(d, v, min((o for o in v if o["en_stock"]), key=lambda o: o["precio"], default=None))
             for d, v in filas]
    filas = ordenar(filas, prefs["orden"])
    h = [f"<!doctype html><html lang='es'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>CD Tracker</title>{LINKS_ICONOS}{ESTILO}</head><body><main>"]
    # Frescura de los datos: el botón dice solo «Actualizar», sin la hora dentro.
    # Al pasar el ratón lo explica (cuánto hace, y la hora exacta entre paréntesis) y
    # el pie la mantiene además en texto plano. Sin búsquedas aún, botón sin tooltip.
    ult = con.execute("SELECT max(ultima_busqueda) FROM discos").fetchone()[0]
    fresco = hace_txt(ult)
    if est["en_curso"]:
        boton = ("<form method='post' action='/parar'>"
                 "<button class='parar' title='Dejar de buscar; lo que quede en cola se descarta'>Parar</button></form>")
    else:
        titulo = (f" title='Última actualización: {fresco} "
                  f"({escape(ult.replace('T', ' '))})'") if fresco else ""
        boton = (f"<form method='post' action='/actualizar'>"
                 f"<button class='actualizar' aria-label='Actualizar'{titulo}><span>Actualizar</span>{ICONO_ACTUALIZAR}</button></form>")
        if not discos and not sin_resultado:
            boton = ""   # con la lista vacía no hay nada que actualizar
    mostrados = f"{'Disco' if len(discos) == 1 else 'Discos'} <span class='badge'>{len(discos)}</span>"
    h.append(f"<header><h1>{LOGO}<a href='{URL_PROYECTO}' target='_blank' rel='noopener' "
             "title='CD Tracker en GitHub' style='color:inherit;text-decoration:none'>CD Tracker</a>"
             "</h1>"
             f"<div class='acciones'>{BOTON_TEMA}"
             f"<form method='get' action='/exportar'><button class='icono' aria-label='Exportar en CSV' "
             f"title='Descargar la lista de discos y el historial de precios en CSV'>{ICONO_EXPORTAR}</button></form>"
             f"<form method='get' action='/registro'><button class='icono' aria-label='Registro' "
             f"title='Registro: lo que ha hecho CD Tracker en las últimas búsquedas'>{ICONO_REGISTRO}</button></form>"
             f"<form method='get' action='/telegram'><button class='icono' aria-label='Telegram' "
             f"title='Telegram: recibir cada día un mensaje con los cambios'>{ICONO_ENVIAR}</button></form>"
             f"{boton}</div></header>")
    if est["en_curso"]:
        # Las dos líneas las pone lineas_progreso; de ahí en adelante el texto, la
        # cuenta y la barra los refresca el script de abajo con cada «/estado».
        linea, detalle = lineas_progreso(est)
        h.append(f"<div class='progreso' id='progreso'>"
                 f"<div class='txt' id='progreso-txt'>{escape(linea)}</div>"
                 "<div class='meta'>"
                 f"<span class='detalle' id='progreso-detalle'>{escape(detalle)}</span>"
                 f"<span class='tiempo' id='progreso-tiempo' title='Tiempo buscando'>⏱ {tiempo_txt(est['transcurrido'] or 0)}</span></div>"
                 "<div class='barra'><div id='progreso-barra'></div></div></div>"
                 f"<script>{JS_PROGRESO}</script>")
    if mensaje:
        h.append(caja_mensaje(mensaje, "msg"))
    if aviso:
        h.append(caja_mensaje(aviso, "aviso", segundos=3))
    h.append(caja_rotas(con))
    # Lo que ha cambiado desde la última visita, arriba del todo: es lo primero que
    # se mira al volver. Sin discos no puede haber cambios y no se pinta nada.
    caja = caja_cambios(con, visita)
    if caja:
        h.append(caja)
    # Una sola fila: «Añadir» a mano, que es lo principal, y a su lado la búsqueda de
    # discografías (MusicBrainz, con portadas y años), plegada, a un clic.
    h.append("<div class='anadir'>"
             "<form method='post' action='/anadir'>"
             "<div class='caja'><input name='artista' placeholder='Artista' aria-label='Artista' required><button type='button' class='limpiar' title='Borrar' aria-label='Borrar' hidden>✕</button></div>"
             "<div class='caja'><input name='titulo' placeholder='Título' aria-label='Título del disco' required><button type='button' class='limpiar' title='Borrar' aria-label='Borrar' hidden>✕</button></div>"
             "<button class='primario'>Añadir</button></form>"
             "<details class='discografia'>"
             "<summary title='Buscar la discografía de un artista en MusicBrainz'>Discografía</summary>"
             # Al enviar, el botón dice «Buscando…»: MusicBrainz tarda unos segundos y así no
             # se pulsa otra vez (lo que además cortaría la respuesta en curso).
             "<form method='get' action='/artista' "
             "onsubmit=\"var b=this.querySelector('.ir');b.disabled=true;b.textContent='Buscando…'\">"
             "<div class='caja'><input name='q' placeholder='Nombre del artista…' "
             "aria-label='Buscar un artista y ver su discografía' required><button type='button' class='limpiar' title='Borrar' aria-label='Borrar' hidden>✕</button></div>"
             "<button class='ir'>Ver discografía</button>"
             "<p class='nota'>Con portadas, año y selección por lote: útil para seguir varios discos de golpe.</p>"
             "</form></details></div>")
    if not discos:
        # Sin discos no hace falta el buscador, pero sí poder elegir las tiendas antes de empezar
        h.append(f"<div class='buscar'>{panel_tiendas(apagadas, encontrados, total)}</div>")
        if sin_resultado:   # sí sigue discos, pero ninguno se ha encontrado: están abajo, apartados
            h.append("<p class='vacio'>Ninguno de tus discos se ha encontrado en CD por ahora. "
                     "Están abajo, en «Discos sin resultado».</p>")
        else:
            h.append(bienvenida(len(TIENDAS) - len(apagadas)))
    else:
        h.append("<div class='buscar'><div class='caja'><span class='lupa'>" + ICONO_LUPA + "</span>"
                 "<input type='search' id='buscar-artista' placeholder='Filtrar mi lista por artista…' "
                 "autocomplete='off' aria-label='Filtrar mi lista por artista'>"
                 "<button type='button' class='limpiar' title='Borrar' aria-label='Borrar' hidden>✕</button>"
                 f"</div>{panel_tiendas(apagadas, encontrados, total)}</div>")
        h.append(barra_vista(prefs, n_agotados, mostrados, len(sin_resultado)))
        if tienda_elegida:
            h.append(aviso_tienda(tienda_elegida, len(filas)))
        if not filas:
            h.append("<p class='vacio'>Ningún disco tiene resultados con estos filtros.</p>")
        h.append("<p class='vacio' id='buscar-nada' hidden>Ningún disco de ese artista con estos filtros.</p>")
    rym = db.enlaces_rym(con)
    for d, visibles, m in filas:
        # La portada lleva al mercado de Discogs, que es donde el álbum se compra en
        # CD (ver mercado_discogs). El tooltip lo cuenta, y es único: la imagen no
        # lleva título para no taparlo.
        url_discogs, aviso = mercado_discogs(d)
        a_portada = (f"<a class='enlace-portada' href='{escape(url_discogs)}' "
                     f"target='_blank' rel='noopener' title='{aviso}' aria-label='{aviso}'>")
        if db.ruta_portada(d["id"]).exists():
            portada = (f"{a_portada}<img class='portada' src='/portadas/{d['id']}.jpg?v={int(db.ruta_portada(d['id']).stat().st_mtime)}' "
                       f"alt='' loading='lazy'></a>")
        else:
            # Sin imagen: la inicial del artista, cada artista siempre con su tono
            portada = (f"{a_portada}<div class='portada vacia {tono_portada(d['artista'])}'>"
                       f"{escape((d['artista'] or '♪')[:1].upper())}</div></a>")
        anio = f" <span class='anio'>({d['anio']})</span>" if d["anio"] else ""
        # Con ofertas, pero todas agotadas: el nombre va en rojo
        sin_stock = bool(d["ofertas"]) and not any(o["en_stock"] for o in d["ofertas"])
        # El precio grande es el botón de compra: lleva a la misma oferta que la Edición
        # de la fila ganadora (la página del producto en la tienda, o el artículo de
        # Discogs). Sin ofertas con stock, no hay a dónde ir: se queda en «—».
        if m:
            comprar = (f"<a class='comprar' href='{escape(m['url'])}' target='_blank' rel='noopener' "
                       f"title='Comprar esta edición en {escape(m['tienda'])}'>{precio(m['precio'])}</a>")
        else:
            comprar = "—"
        h.append(f"<section id='d{d['id']}' class='disco{' sin-stock' if sin_stock else ''}' "
                 f"data-artista='{escape(normalizar(d['artista']))}'><div class='cab'>{portada}"
                 f"<div class='nombre'><span class='art'>{enlace_rym(d['artista'], rym)}</span> "
                 f"<span class='tit'><span class='guion'>– </span><a class='historial' href='/disco/{d['id']}' "
                 f"title='Ver el historial de precios'>{escape(d['titulo'])}</a></span>{anio}</div>"
                 f"<div class='mejor'><div class='p{' pegatina' if m else ''}'>{comprar}</div>"
                 f"<div class='s'>{enlace_tienda(m['tienda']) if m else ('sin stock' if d['ofertas'] else '')}</div></div>"
                 + ("<button type='button' class='link exp' onclick='alternarDisco(this)' "
                    "title='Mostrar las tiendas de este disco' aria-expanded='false'>" + CHEVRON_DER + "</button>" if visibles else "")
                 + f"<form method='post' action='/actualizar'><input type='hidden' name='id' value='{d['id']}'>"
                 f"<button class='link' title='Buscar ahora solo este disco' aria-label='Buscar ahora solo este disco'>↻</button></form>"
                 f"<form method='post' action='/borrar' onsubmit=\"return confirm('¿Dejar de seguir este disco?')\">"
                 f"<input type='hidden' name='id' value='{d['id']}'><button class='link' title='Dejar de seguir este disco' aria-label='Dejar de seguir este disco'>✕</button></form>"
                 "</div>")
        if not visibles:
            if not d["ultima_busqueda"]:
                txt = "Buscando discos…" if est["en_curso"] else "Todavía no se ha buscado. Pulsa ↻."
            elif d["ofertas"]:
                txt = "Agotado en todas las tiendas. Aparecerá aquí cuando vuelva a haber stock."
            elif d["busqueda_incompleta"]:
                # La última búsqueda no llegó a terminarse (fallaron tiendas): el disco
                # podría estar en una de ellas, así que no se puede decir «ninguna tienda».
                txt = f"La búsqueda no se ha completado ({escape(d['busqueda_incompleta'])}): se volverá a buscar."
            else:
                txt = "No se ha encontrado en CD en ninguna tienda."
            h.append(f"<div class='vacio'>{txt}</div>{recuperar(d)}</section>")
            continue
        h.append("<div class='tabla'><table><tr class='cabecera'><th>Tienda</th><th>Edición</th>"
                 "<th class='num'>Precio</th><th></th></tr>")
        for i, o in enumerate(visibles):   # de más barata a más cara, y las agotadas al final
            # La ganadora es la que enseña el precio grande de la cabecera; solo se señala
            # con más de una edición a la vista (con una sola no hay nada que comparar).
            gana = m is not None and len(visibles) > 1 and o["id"] == m["id"]
            clase = "ganadora" if gana else ("" if o["en_stock"] else "agotado")
            if i >= MAX_TIENDAS_VISTA:
                clase = f"{clase} extra".strip()
            titulo = " title='La oferta más barata con stock ahora mismo'" if gana else ""
            h.append(f"<tr class='{clase}'{titulo}>"
                     f"<td class='t'>{enlace_tienda(o['tienda'])}</td>"
                     f"{celda_edicion(o)}"
                     f"<td class='num'>{precio(o['precio'])}</td>"
                     f"<td class='quitar'><form method='post' action='/descartar'>"
                     f"<input type='hidden' name='id' value='{o['id']}'>"
                     f"<button class='link' title='Descartar esta edición: no es la que buscas' aria-label='Descartar esta edición'>✕</button></form></td></tr>")
        sobran = len(visibles) - MAX_TIENDAS_VISTA
        mas = (f"<button type='button' class='mas' data-n='{sobran}' onclick='alternarMas(this)' "
               f"aria-expanded='false'>Ver {sobran} más{CHEVRON_ABAJO}</button>") if sobran > 0 else ""
        h.append(f"</table>{mas}</div>{recuperar(d)}</section>")
    # Pie, todo en una fila: los discos sin resultado y, a la derecha, cuánto hace de la última
    # actualización (un reloj y «18 h»; la frase entera y la hora, en el tooltip) y el salto arriba.
    hace = f"<time datetime='{escape(ult)}'>{hace_corto(ult)}</time>" if ult else "nunca"
    detalle = f"Actualizado {fresco} ({ult.replace('T', ' ')})" if ult else "Todavía no se ha actualizado nunca"
    h.append(f"<div class='abajo'>{lista_sin_resultados(con)}<div class='utiles'>"
             f"<span class='actualizacion' title='{escape(detalle)}'>{ICONO_RELOJ}<span class='oculto'>Actualizado: </span>{hace}</span>"
             "<a class='icono subir' href='#' title='Volver arriba' aria-label='Volver arriba' "
             f"onclick=\"window.scrollTo({{top:0,behavior:'smooth'}});return false\">{ICONO_ARRIBA}</a></div></div>")
    if discos:
        h.append(f"<script>{JS_BUSCAR}</script>")
    if ult:
        h.append(f"<script>{JS_HACE % max(0, round((datetime.now() - datetime.fromisoformat(ult)).total_seconds()))}</script>")
    h.append(f"<script>{JS_LIMPIAR}</script>")  # después del buscador: así ve el texto que este recupera
    h.append(f"<script>{JS_TIENDAS}</script>")  # la hoja de tiendas; sin selector no hace nada
    h.append("</main></body></html>")
    return "".join(h)


CLASES_EXTRA = (("ep", "EPs"), ("directo", "Directos"), ("recopilatorio", "Recopilatorios"))


def _pagina_simple(cuerpo, titulo="CD Tracker · Buscar por artista", volver="/"):
    return ("<!doctype html><html lang='es'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(titulo)}</title>{LINKS_ICONOS}{ESTILO}</head><body><main>"
            f"<header><h1>{LOGO}<a href='/' style='color:inherit;text-decoration:none'>CD Tracker</a></h1><div class='acciones'>{BOTON_TEMA}</div></header>"
            f"<p class='volver'><a href='{volver}'>← Volver a mi lista</a></p>"
            f"{cuerpo}</main></body></html>")


def _discografia_html(con, mbid, q, ver, art=None):
    if art is None:
        art = musicbrainz.artista(mbid)
    discos = musicbrainz.discografia(mbid)
    siguiendo = {(normalizar(d["artista"]), normalizar(d["titulo"]))
                 for d in con.execute("SELECT artista, titulo FROM discos WHERE sin_resultados IS NULL")}
    otro = urllib.parse.urlencode({"q": q or art["nombre"], "elegir": 1})
    aclara = f" <span class='a'>({escape(art['aclaracion'])})</span>" if art.get("aclaracion") else ""
    h = [f"<h2>{escape(art['nombre'])}{aclara}</h2>"
         f"<p><a href='/artista?{escape(otro)}'>otro artista</a></p>",
         "<form method='get' action='/artista' class='artista-opciones'>"
         f"<input type='hidden' name='id' value='{escape(mbid)}'>"
         + (f"<input type='hidden' name='q' value='{escape(q)}'>" if q else "")]
    for clave, nombre in CLASES_EXTRA:
        marca = " checked" if clave in ver else ""
        h.append(f"<label><input type='checkbox' name='ver' value='{clave}'{marca}> {nombre}</label>")
    h.append("<button>Aplicar</button></form>")
    aviso = (f"<p class='vacio'>Solo se muestran los primeros {musicbrainz.MAX_PAGINAS * musicbrainz.POR_PAGINA} "
             "discos.</p>" if getattr(discos, "truncada", False) else "")
    visibles = [d for d in discos if d["clase"] == "album" or d["clase"] in ver]
    if not visibles:
        h.append("<p class='vacio'>No hay discos de este tipo.</p>")
        return "".join(h) + aviso
    h.append("<form method='post' action='/seguir'>"
             f"<input type='hidden' name='artista' value='{escape(art['nombre'])}'>")
    for d in visibles:
        portada = (f"<img loading='lazy' alt='' src='{escape(musicbrainz.URL_PORTADA.format(d['mbid']))}' "
                   "onerror=\"this.style.visibility='hidden'\">")
        anio = f"<div class='a'>{d['anio']}</div>" if d["anio"] else ""
        info = f"{portada}<div class='t'>{escape(d['titulo'])}{anio}</div>"
        if (normalizar(art["nombre"]), normalizar(d["titulo"])) in siguiendo:
            h.append(f"<div class='artista-fila'>{info}<span class='ya'>ya lo sigues</span></div>")
            continue
        m = escape(d["mbid"])
        h.append(f"<div class='artista-fila'><label><input type='checkbox' name='rg' value='{m}'>{info}</label>"
                 f"<input type='hidden' name='titulo_{m}' value='{escape(d['titulo'])}'>"
                 f"<input type='hidden' name='anio_{m}' value='{d['anio'] or ''}'></div>")
    h.append("<p><button class='primario'>Seguir los marcados</button></p></form>" + aviso)
    return "".join(h)


NO_ENCONTRADO = ("<p class='vacio'>No he encontrado a ese artista en MusicBrainz. "
                 "Puedes añadir el disco a mano en <a href='/'>la página principal</a>.</p>")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def pagina_artista(con, q="", mbid="", ver=frozenset(), elegir=False):
    """Buscar por artista: candidatos de MusicBrainz o, con un artista elegido, su discografía."""
    if mbid and not UUID.fullmatch(mbid):
        return _pagina_simple(NO_ENCONTRADO)
    art = None
    try:
        if not mbid:
            candidatos = musicbrainz.buscar_artistas(q) if q.strip() else []
            claro = None if elegir else musicbrainz.candidato_claro(candidatos)
            if claro:
                mbid, art = claro["mbid"], claro
            elif not candidatos:
                return _pagina_simple(NO_ENCONTRADO)
            else:
                h = ["<h2>¿Qué artista?</h2><ul class='artista-lista'>"]
                for c in candidatos:
                    enlace = urllib.parse.urlencode({"id": c["mbid"], "q": q})
                    detalle = " · ".join(x for x in (c["aclaracion"], c["pais"], c["anios"]) if x)
                    h.append(f"<li><a href='/artista?{escape(enlace)}'>{escape(c['nombre'])}</a>"
                             f"<div class='a'>{escape(detalle)}</div></li>")
                h.append("</ul>")
                return _pagina_simple("".join(h))
        return _pagina_simple(_discografia_html(con, mbid, q, ver, art))
    except musicbrainz.ErrorMusicBrainz as e:
        if e.codigo == 404:
            return _pagina_simple(NO_ENCONTRADO)
        return _pagina_simple("<p class='vacio'>MusicBrainz no responde, prueba en un momento.</p>")


LINEA_DE_REGISTRO = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (\w+)")


def registro_html(lineas):
    """Las líneas del registro, escapadas; los avisos y errores (y lo que cuelga de ellos, como el
    detalle de un fallo) en rojo."""
    salida, rojo = [], False
    for linea in lineas:
        m = LINEA_DE_REGISTRO.match(linea)
        if m:
            rojo = m.group(1) in ("WARNING", "ERROR", "CRITICAL")
        texto = escape(linea)
        salida.append(f"<span class='mal'>{texto}</span>" if rojo else texto)
    return "\n".join(salida)


def pagina_registro(n=300):
    lineas = registro.ultimas_lineas(RUTA_REGISTRO, n)
    cuerpo = ("<h2>Registro</h2>"
              f"<p class='vacio'>Últimas {len(lineas)} líneas de {escape(RUTA_REGISTRO.name)}, "
              "las más recientes abajo.</p>"
              f"<pre class='registro'>{registro_html(lineas) or 'Todavía no hay nada registrado.'}</pre>")
    return _pagina_simple(cuerpo)


def csv_discos(con):
    """La lista de discos seguidos (la misma que muestra la web, con su mejor precio
    ahora mismo) como CSV. Va con ';' como separador y con BOM para que Excel y
    LibreOffice lo abran bien: los acentos se ven y las comas de los títulos no estorban."""
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(["id", "artista", "título", "año", "añadido", "objetivo (€)", "mejor precio (€)",
                "tienda del mejor precio", "ofertas", "última búsqueda", "estado"])
    for d in datos(con):
        if d["mejor"]:
            estado = ""   # hay mejor precio con stock: es lo que enseña la web, sin estado que contar
        elif not d["ultima_busqueda"]:
            estado = "todavía sin buscar"
        elif d["ofertas"]:
            estado = "agotado"
        elif d["busqueda_incompleta"]:
            estado = "búsqueda incompleta"
        else:
            estado = "sin resultados"
        w.writerow([d["id"], d["artista"], d["titulo"],
                    d["anio"] or "",
                    d["creado"].replace("T", " "),
                    euros_csv(d["precio_objetivo"]),
                    euros_csv(d["mejor"]["precio"]) if d["mejor"] else "",
                    d["mejor"]["tienda"] if d["mejor"] else "",
                    len(d["ofertas"]),
                    d["ultima_busqueda"].replace("T", " ") if d["ultima_busqueda"] else "",
                    estado])
    return ("\ufeff" + salida.getvalue()).encode("utf-8")


def csv_historial(con):
    """Todo el historial de precios guardado (de todas las ofertas, también las
    descartadas o de tiendas apagadas) como CSV, en el mismo formato que csv_discos."""
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(["disco", "artista", "título", "tienda", "edición", "fecha", "precio (€)", "en stock"])
    for r in con.execute(
            "SELECT d.id AS id, d.artista, d.titulo, o.tienda, o.nombre, p.fecha, p.precio, p.en_stock "
            "FROM precios p JOIN ofertas o ON o.id = p.oferta_id JOIN discos d ON d.id = o.disco_id "
            "ORDER BY d.artista COLLATE NOCASE, d.titulo COLLATE NOCASE, d.id, p.fecha"):
        w.writerow([r["id"], r["artista"], r["titulo"], r["tienda"], r["nombre"],
                    r["fecha"].replace("T", " "), euros_csv(r["precio"]),
                    "sí" if r["en_stock"] else "no"])
    return ("\ufeff" + salida.getvalue()).encode("utf-8")


PAUSA_ENTRE_BUSQUEDAS = 30 * 60   # segundos; lo guardado con menos separación es de la misma búsqueda
MESES = "ene feb mar abr may jun jul ago sep oct nov dic".split()


def fecha_corta(t):
    """'2026-12-05T10:00:00' -> '5 dic 2026'."""
    f = datetime.fromisoformat(t)
    return f"{f.day} {MESES[f.month - 1]} {f.year}"


def historial_mejor_precio(con, disco_id):
    """Cómo ha ido el mejor precio con stock de un disco. Devuelve (puntos, mínimo, actual):
      puntos: [(fecha, oferta o None)], uno por cada vez que cambió; None es agotado en todas.
      mínimo: la oferta con stock más barata que ha habido nunca (la primera vez), o None.
      actual: la oferta más barata con stock ahora mismo, o None.
    Cada oferta es un dict con precio, tienda, url, formato y fecha.

    Las tiendas responden una a una, así que durante una búsqueda el mejor precio baja a
    escalones que no son cambios de verdad: de cada búsqueda cuenta solo cómo queda al acabar.
    Como en la lista, no entran las ediciones descartadas ni las tiendas apagadas."""
    apagadas = db.tiendas_apagadas(con)
    filas = [dict(r) for r in con.execute(
        "SELECT o.id AS oid, o.tienda, o.url, o.formato, p.fecha, p.precio, p.en_stock "
        "FROM precios p JOIN ofertas o ON o.id = p.oferta_id "
        "WHERE o.disco_id = ? AND o.descartada = 0 ORDER BY p.fecha, p.rowid", (disco_id,))
        if r["tienda"] not in apagadas]
    puntos, estado, mejor, inicio = [], {}, None, None
    for i, r in enumerate(filas):
        estado[r["oid"]] = r
        inicio = inicio or r["fecha"]
        if i + 1 < len(filas):
            hasta_la_siguiente = datetime.fromisoformat(filas[i + 1]["fecha"]) - datetime.fromisoformat(r["fecha"])
            if hasta_la_siguiente.total_seconds() < PAUSA_ENTRE_BUSQUEDAS:
                continue   # la misma búsqueda sigue
        mejor = min((o for o in estado.values() if o["en_stock"]), key=lambda o: o["precio"], default=None)
        if not puntos or (mejor and mejor["precio"]) != (puntos[-1][1] and puntos[-1][1]["precio"]):
            puntos.append((inicio, mejor))
        inicio = None
    minimo = min((r for r in filas if r["en_stock"]), key=lambda r: (r["precio"], r["fecha"]), default=None)
    return puntos, minimo, mejor


def _marcas_eje(bajo, alto):
    """Precios redondos (en céntimos) para el eje: entre 2 y 5, que abarquen de bajo a alto."""
    for paso in (50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000):
        primera, ultima = bajo // paso * paso, -(-alto // paso) * paso
        if primera == ultima:
            primera, ultima = max(0, primera - paso), ultima + paso
        if (ultima - primera) / paso <= 4:
            break
    return list(range(primera, ultima + 1, paso))


JS_GRAFICO = """
(function () {
  var t = document.getElementById('trazado'), p = JSON.parse(t.dataset.puntos);
  var guia = t.querySelector('.guia'), globo = t.querySelector('.globo');
  function ver(ev) {
    var r = t.getBoundingClientRect(), x = Math.min(100, Math.max(0, (ev.clientX - r.left) / r.width * 100)), i = 0;
    while (i + 1 < p.length && p[i + 1].x <= x) i++;
    guia.hidden = globo.hidden = false;
    guia.style.left = x + '%';
    globo.querySelector('b').textContent = p[i].precio;
    globo.querySelector('span').textContent = p[i].detalle;
    globo.style.left = Math.min(Math.max(0, r.width * x / 100 + 10), r.width - globo.offsetWidth) + 'px';
  }
  function quitar() { guia.hidden = globo.hidden = true; }
  t.addEventListener('pointermove', ver);
  t.addEventListener('pointerdown', ver);
  t.addEventListener('pointerleave', quitar);
})();
"""


def grafico_precio(puntos, minimo, fin):
    """El mejor precio a lo largo del tiempo, en escalones (vale hasta que cambia). Las líneas van en un
    SVG que se estira al ancho que haya; los textos, en HTML encima, para que no se deformen."""
    t0 = datetime.fromisoformat(puntos[0][0]).timestamp()
    t1 = max(datetime.fromisoformat(fin).timestamp(), t0 + 1)
    x = lambda f: round((datetime.fromisoformat(f).timestamp() - t0) / (t1 - t0) * 100, 2)
    precios = [o["precio"] for _, o in puntos if o] + [minimo["precio"]]
    marcas = _marcas_eje(min(precios), max(precios))
    paso = marcas[1] - marcas[0]
    if (min(precios) - marcas[0]) / (marcas[-1] - marcas[0]) < .15 and marcas[0] >= paso:
        marcas.insert(0, marcas[0] - paso)   # sitio para el rótulo «mín.», que va debajo de su punto
    y = lambda c: round((marcas[-1] - c) / (marcas[-1] - marcas[0]) * 100, 2)

    linea, franjas, previo = "", "", None
    for i, (f, o) in enumerate(puntos):
        desde, hasta = x(f), x(puntos[i + 1][0]) if i + 1 < len(puntos) else 100
        if o:
            linea += f"{'V' if previo else f'M{desde} '}{y(o['precio'])}H{hasta}"
        else:
            franjas += f"<rect x='{desde}' y='0' width='{round(hasta - desde, 2)}' height='100' fill='var(--line)' opacity='.6'/>"
        previo = o
    rejilla = "".join(f"<div class='rejilla' style='top:{y(m)}%'><span>{euros(m).replace(',00', '')}</span></div>"
                      for m in marcas)
    xm, ym = x(minimo["fecha"]), y(minimo["precio"])
    lado = f"right:{round(100 - xm, 2)}%" if xm > 50 else f"left:{xm}%"
    ultimo = puntos[-1][1]
    final = (f"<i class='punto' style='left:100%;top:{y(ultimo['precio'])}%'></i>"
             if ultimo and ultimo["precio"] != minimo["precio"] else "")
    datos_js = json.dumps([{"x": x(f), "precio": euros(o["precio"]) if o else "Agotado",
                            "detalle": (f"{o['tienda']} · " if o else "") + f"desde el {fecha_corta(f)}"} for f, o in puntos],
                          ensure_ascii=False)
    aviso = "<p class='nota'>En gris, cuando estaba agotado en todas las tiendas.</p>" if franjas else ""
    return ("<figure class='grafico'><figcaption>Mejor precio con stock</figcaption>"
            f"<div class='trazado' id='trazado' data-puntos='{escape(datos_js)}'>{rejilla}"
            f"<svg viewBox='0 0 100 100' preserveAspectRatio='none' aria-hidden='true'>{franjas}"
            f"<path d='{linea}' fill='none' stroke='var(--accent)' stroke-width='2' stroke-linejoin='round' vector-effect='non-scaling-stroke'/></svg>"
            f"{final}<i class='punto min' style='left:{xm}%;top:{ym}%'></i>"
            f"<span class='rotulo' style='{lado};top:{ym}%'>mín. {euros(minimo['precio'])}</span>"
            "<div class='guia' hidden></div><div class='globo' hidden><b></b><span></span></div></div>"
            f"<div class='fechas'><span>{fecha_corta(datetime.fromtimestamp(t0).isoformat())}</span>"
            f"<span>{fecha_corta(datetime.fromtimestamp(t1).isoformat())}</span></div>{aviso}</figure>"
            f"<script>{JS_GRAFICO}</script>")


MAX_CAMBIOS = 30


def pagina_disco(con, disco_id):
    """Historial de precios de un disco: el precio de ahora, el más bajo que ha tenido, el
    gráfico y la lista de cambios. None si el disco no existe."""
    d = con.execute("SELECT * FROM discos WHERE id = ?", (disco_id,)).fetchone()
    if not d:
        return None
    titulo = f"{d['artista']} – {d['titulo']}"
    portada = (f"<img class='portada' src='/portadas/{d['id']}.jpg?v={int(db.ruta_portada(d['id']).stat().st_mtime)}' alt=''>"
               if db.ruta_portada(d["id"]).exists() else "")
    anio = f" ({d['anio']})" if d["anio"] else ""
    h = [f"<div class='ficha'>{portada}<div><h2>{enlace_rym(d['artista'], db.enlaces_rym(con))}</h2>"
         f"<div class='sub'>{escape(d['titulo'])}{anio}</div></div></div>"]
    puntos, minimo, ahora = historial_mejor_precio(con, disco_id)
    if not minimo:
        h.append("<p class='vacio'>Todavía no hay precios guardados de este disco: no se ha visto con stock en ninguna tienda.</p>")
        return _pagina_simple("".join(h), titulo=f"{titulo} · CD Tracker", volver=f"/#d{d['id']}")

    def donde(o):
        marca = " <span class='origen' title='Vendedor de Discogs'>Discogs</span>" if o["tienda"] in DE_DISCOGS else ""
        etiquetas = "".join(f" <span class='fmt'>{escape(e)}</span>" for e in etiquetas_formato(o["formato"]))
        return f"{marca}{etiquetas}"
    if ahora:
        cifra = (f"<div class='p'>{precio(ahora['precio'])}</div><div class='nota'><a href='{escape(ahora['url'])}' target='_blank' "
                 f"rel='noopener' title='Abrir esta edición en la tienda'>{escape(ahora['tienda'])}</a>{donde(ahora)}</div>")
    else:
        cifra = f"<div class='p'>Agotado</div><div class='nota'>desde el {fecha_corta(puntos[-1][0])}</div>"
    h.append(f"<div class='cifras'><div class='cifra'><div class='que'>Ahora</div>{cifra}</div>"
             f"<div class='cifra'><div class='que'>Más bajo hasta ahora</div><div class='p'>{precio(minimo['precio'])}</div>"
             f"<div class='nota'>{escape(minimo['tienda'])}{donde(minimo)} · {fecha_corta(minimo['fecha'])}</div></div></div>")
    solo_un_precio = len(puntos) == 1
    if solo_un_precio:
        h.append(f"<p class='veredicto'>No ha cambiado desde que se encontró, el {fecha_corta(puntos[0][0])}.</p>")
    elif ahora and ahora["precio"] == minimo["precio"]:
        h.append("<p class='veredicto minimo'>Está en su precio más bajo.</p>")
    elif ahora:
        h.append(f"<p class='veredicto'>Ahora cuesta {euros(ahora['precio'] - minimo['precio'])} más que en su mejor momento.</p>")
    fin = max(d["ultima_busqueda"] or "", puntos[-1][0])
    if solo_un_precio and datetime.fromisoformat(fin) - datetime.fromisoformat(puntos[0][0]) < timedelta(days=1):
        h.append("<p class='vacio'>El gráfico saldrá cuando haya al menos un día de historial.</p>")
    else:
        h.append(grafico_precio(puntos, minimo, fin))

    if not solo_un_precio:
        filas = []
        for i in range(len(puntos) - 1, -1, -1):
            f, o = puntos[i]
            antes = puntos[i - 1][1] if i else None
            dif = ""
            if o and antes:
                baja = o["precio"] < antes["precio"]
                dif = f"<span class='{'baja' if baja else 'sube'}'>{'▼' if baja else '▲'} {euros(abs(o['precio'] - antes['precio']))}</span>"
            filas.append(f"<tr><td>{fecha_corta(f)}</td><td>{escape(o['tienda']) if o else 'Agotado en todas'}</td>"
                         f"<td class='num'>{precio(o['precio']) if o else '—'}</td><td class='num'>{dif}</td></tr>")
        h.append("<div class='cambios-precio'><table><tr><th>Fecha</th><th>Tienda</th><th class='num'>Precio</th>"
                 f"<th class='num'>Cambio</th></tr>{''.join(filas[:MAX_CAMBIOS])}</table></div>")
        if len(filas) > MAX_CAMBIOS:
            h.append(f"<p class='vacio'>Los {MAX_CAMBIOS} últimos de {len(filas)} cambios. Todos están en <a href='/exportar'>Exportar</a>.</p>")
    h.append("<p class='vacio'>Cuenta el precio más barato con stock en tus tiendas activas, sin las ediciones que has descartado. "
             "Los precios de Discogs no incluyen el envío.</p>")
    return _pagina_simple("".join(h), titulo=f"{titulo} · CD Tracker", volver=f"/#d{d['id']}")


def _ultima_copia():
    hechas = copias.existentes()
    if not hechas:
        return "aún no hay ninguna"
    return f"{len(hechas)} guardada{'' if len(hechas) == 1 else 's'}; la última, del {fecha_corta(hechas[-1].stem[-10:])}"


def pagina_exportar(con):
    n_discos = con.execute("SELECT count(*) FROM discos WHERE sin_resultados IS NULL").fetchone()[0]
    n_ofertas = con.execute("SELECT count(*) FROM ofertas").fetchone()[0]
    n_precios = con.execute("SELECT count(*) FROM precios").fetchone()[0]
    cuerpo = ("<h2>Exportar</h2>"
              "<p class='vacio'>Dos archivos CSV que se abren con Excel, LibreOffice o cualquier hoja de "
              "cálculo: la lista de discos con su mejor precio ahora mismo, y todo el historial de precios "
              "guardado (cada cambio de precio o de stock, de cada oferta).</p>"
              "<div class='descargas'>"
              "<a href='/exportar/discos.csv'>Lista de discos (CSV)</a>"
              "<a href='/exportar/historial.csv'>Historial de precios (CSV)</a></div>"
              f"<p class='vacio'>Ahora mismo: {n_discos} discos en seguimiento, {n_ofertas} ofertas conocidas "
              f"y {n_precios} precios en el historial.</p>"
              "<p class='vacio'>Esta copia es cómoda para mirar o analizar los datos, pero no es la copia de "
              "seguridad completa: esa la hace CD Tracker cada día por su cuenta, en la carpeta "
              f"<code>{escape(str(copias.carpeta()))}</code> ({_ultima_copia()}).</p>")
    return _pagina_simple(cuerpo, titulo="CD Tracker · Exportar")


def _boton_telegram(accion, texto, clase=""):
    return (f"<form method='post' action='/telegram'><input type='hidden' name='accion' value='{accion}'>"
            f"<button class='{clase}'>{texto}</button></form>")


def pagina_telegram(con, mensaje=""):
    """Los tres estados del aviso por Telegram: sin bot, con bot sin enlazar, y enlazado."""
    h = ["<h2>Telegram</h2>", "<p class='vacio'>Un mensaje al día, al acabar la actualización automática, con todo "
         "lo que ha cambiado: discos más baratos o más caros, los que vuelven o se agotan y las ediciones nuevas.</p>"]
    if mensaje:
        h.append(caja_mensaje(mensaje, "msg"))
    hora = os.environ.get("CDTRACKER_ACTUALIZAR_A", "").strip()
    chat = telegram.enlazado(con)
    if not telegram.token():
        h.append("<ol class='pasos'><li>En Telegram, abre <a href='https://t.me/BotFather' target='_blank' rel='noopener'>@BotFather</a> "
                 "y mándale <code>/newbot</code>. Te pedirá un nombre (por ejemplo, <i>CD Tracker</i>) y un usuario que acabe en <i>bot</i>.</li>"
                 "<li>Te dará un <b>token</b>, parecido a <code>123456789:AAE…</code>. Cópialo: es una contraseña, no lo compartas.</li>"
                 f"<li>Pégalo en un archivo de texto llamado <code>telegram_token.txt</code> y guárdalo en la carpeta de tus datos, "
                 f"junto a <code>cdtracker.db</code> (<code>{escape(str(telegram.ruta_token()))}</code>; en el NAS, la carpeta <code>datos</code>).</li>"
                 "<li>Vuelve aquí y recarga la página. No hace falta reiniciar nada.</li></ol>")
    elif chat:
        h.append(f"<p class='vacio'>✓ Conectado con <b>{escape(chat['nombre'])}</b>. El próximo mensaje contará los cambios "
                 f"desde {cuando_txt(chat['hasta'])}.</p><div class='descargas'>"
                 f"{_boton_telegram('prueba', 'Enviar prueba', 'primario')}{_boton_telegram('desconectar', 'Desconectar')}</div>")
        if not hora:
            h.append("<p class='vacio'>⚠ La actualización automática está desactivada, así que no se enviará nada: el mensaje "
                     "sale al acabar esa actualización (<code>CDTRACKER_ACTUALIZAR_A</code>).</p>")
    else:
        try:
            bot = telegram.nombre_bot()
        except telegram.ErrorTelegram as e:
            h.append(f"<p class='vacio'>⚠ No se puede usar el bot: {escape(str(e))}. Revisa "
                     f"<code>{escape(str(telegram.ruta_token()))}</code> y recarga la página.</p>")
        else:
            h.append(f"<ol class='pasos'><li>Abre <a href='https://t.me/{escape(bot)}?start={telegram.codigo()}' target='_blank' "
                     f"rel='noopener'>@{escape(bot)}</a> y pulsa <b>Iniciar</b>. (O mándale este código: <code>{telegram.codigo()}</code>)</li>"
                     "<li>Vuelve aquí y pulsa <b>Conectar</b>.</li></ol>"
                     f"<div class='descargas'>{_boton_telegram('conectar', 'Conectar', 'primario')}</div>")
    return _pagina_simple("".join(h), titulo="CD Tracker · Telegram")


def accion_telegram(con, accion):
    """Lo que hacen los botones de /telegram. Devuelve el mensaje para la página."""
    try:
        if accion == "conectar":
            nombre = telegram.enlazar(con, datetime.now().replace(hour=0, minute=0, second=0).isoformat(timespec="seconds"))
            return (f"Conectado con {nombre}. Prueba a enviar un mensaje." if nombre
                    else "Aún no ha llegado tu código. Abre el bot con el enlace, pulsa «Iniciar» y vuelve a probar.")
        if accion == "desconectar":
            telegram.desenlazar(con)
            return "Desconectado: ya no se enviarán mensajes."
        chat = telegram.enlazado(con)
        if accion == "prueba" and chat:
            lineas = mensaje_cambios(cambios_desde(con, chat["hasta"]), chat["hasta"])
            telegram.enviar(chat["chat"], ["<i>Mensaje de prueba</i>", *lineas], reintentos=())
            return "Prueba enviada: mira Telegram."
    except telegram.ErrorTelegram as e:
        return f"No ha funcionado: {e}."
    return ""


class Servidor(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """Un fallo al atender una página va al registro (con el número de ficheros abiertos), no solo a la consola."""
        abiertos = registro.ficheros_abiertos()
        registro.log.exception("Error atendiendo una petición de %s%s", client_address[0],
                               f" (ficheros abiertos: {abiertos[0]} de {abiertos[1]})" if abiertos else "")


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        # Si el navegador corta la conexión antes de recibir la respuesta (se pulsa
        # otra vez o se cambia de página mientras MusicBrainz responde), no es un
        # error: no hay a quién contestar. Sin esto sale un traceback en la terminal.
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass
        except (sqlite3.Error, OSError) as e:
            # Base de datos que no se abre, disco lleno, demasiados ficheros abiertos...:
            # al registro, y la página dice qué pasa en vez de quedarse en blanco.
            abiertos = registro.ficheros_abiertos()
            registro.log.exception("Error de datos o de ficheros en %s %s%s", getattr(self, "command", "?"),
                                   getattr(self, "path", "?"),
                                   f" (ficheros abiertos: {abiertos[0]} de {abiertos[1]})" if abiertos else "")
            try:
                self._html(_pagina_simple("<p class='vacio'>No he podido acceder a los datos "
                                          f"({escape(str(e))}). El detalle está en el "
                                          "<a href='/registro'>Registro</a>.</p>"), 500)
            except Exception:
                pass

    def _html(self, cuerpo, codigo=200, cookie=None):
        b = cuerpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _csv(self, archivo, cuerpo):
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f"attachment; filename=\"{archivo}\"")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _portada(self, disco_id):
        ruta = db.ruta_portada(disco_id)
        if not ruta.is_file():
            return self._html("Sin portada", 404)
        datos = ruta.read_bytes()
        # Puede venir de una tienda como PNG o WebP aunque se guarde como .jpg
        if datos.startswith(b"\x89PNG"):
            tipo = "image/png"
        elif datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
            tipo = "image/webp"
        elif datos[:3] == b"GIF":
            tipo = "image/gif"
        else:
            tipo = "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(datos)

    def _icono(self, archivo, tipo):
        if archivo is None:
            datos = FAVICON_SVG.encode("utf-8")
        else:
            ruta = CARPETA_ICONOS / archivo
            if not ruta.is_file():
                return self._html("Sin icono", 404)
            datos = ruta.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "max-age=604800")
        self.end_headers()
        self.wfile.write(datos)

    def _volver(self, mensaje="", disco_id=None, pagina="/"):
        self.send_response(303)
        # Con disco_id se vuelve a ese disco en la página, no arriba del todo
        self.send_header("Location", pagina + ("?msg=" + urllib.parse.quote(mensaje) if mensaje else "")
                         + (f"#d{disco_id}" if disco_id else ""))
        self.end_headers()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        m = re.fullmatch(r"/portadas/(\d+)\.jpg", u.path)
        if m:
            return self._portada(int(m[1]))
        if u.path in ICONOS:
            return self._icono(*ICONOS[u.path])
        if u.path == "/estado":
            estado = actualizador.estado()
            if estado["en_curso"]:  # qué hay guardado: si cambia, la página se refresca con los resultados nuevos
                con = db.conectar()
                try:
                    estado["huella"] = list(con.execute(
                        "SELECT (SELECT COUNT(*) FROM ofertas), (SELECT MAX(visto) FROM ofertas),"
                        " (SELECT COUNT(portada_fuente) FROM discos)").fetchone())
                finally:
                    con.close()
            b = json.dumps(estado).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/registro":
            return self._html(pagina_registro())
        m = re.fullmatch(r"/disco/(\d{1,15})", u.path)
        if m:
            con = db.conectar()
            try:
                html = pagina_disco(con, int(m[1]))
            finally:
                con.close()
            if html is None:
                return self._html(_pagina_simple("<p class='vacio'>Ese disco ya no está en tu lista.</p>", titulo="CD Tracker"), 404)
            return self._html(html)
        if u.path == "/telegram":
            con = db.conectar()
            try:
                return self._html(pagina_telegram(con, q.get("msg", [""])[0]))
            finally:
                con.close()
        if u.path == "/exportar":
            con = db.conectar()
            try:
                return self._html(pagina_exportar(con))
            finally:
                con.close()
        m = re.fullmatch(r"/exportar/(discos|historial)\.csv", u.path)
        if m:
            con = db.conectar()
            try:
                cuerpo = csv_discos(con) if m[1] == "discos" else csv_historial(con)
            finally:
                con.close()
            return self._csv(f"cdtracker-{m[1]}-{db.ahora()[:10]}.csv", cuerpo)
        if u.path == "/artista":
            con = db.conectar()
            try:
                return self._html(pagina_artista(con, q.get("q", [""])[0], q.get("id", [""])[0],
                                                 set(q.get("ver", [])), elegir="elegir" in q))
            finally:
                con.close()
        if u.path != "/":
            return self._html("No encontrado", 404)
        cambios = {k: q[k][0] for k in PREFERENCIAS if k in q and q[k][0] in PREFERENCIAS[k]}
        if cambios:
            # Se recuerdan en cookies para que se mantengan tras añadir, borrar o actualizar.
            self.send_response(303)
            for k, v in cambios.items():
                self.send_header("Set-Cookie", f"{k}={v}; Path=/; Max-Age=31536000; SameSite=Lax")
            self.send_header("Location", "/")
            self.end_headers()
            return
        prefs = leer_preferencias(self.headers.get("Cookie"))
        msg = q.get("msg", [""])[0]
        # Cuándo se abrió por última vez la página (cookie «visita», la pone cada
        # respuesta de abajo): la línea de cambios compara con esa fecha.
        galleta = SimpleCookie()
        try:
            galleta.load(self.headers.get("Cookie") or "")
        except Exception:
            pass
        visita = galleta["visita"].value if "visita" in galleta else None
        con = db.conectar()
        try:
            self._html(pagina(con, msg, prefs, aviso=q.get("aviso", [""])[0], visita=visita),
                       cookie=f"visita={db.ahora()}; Path=/; Max-Age=31536000; SameSite=Lax")
        finally:
            con.close()

    def do_POST(self):
        largo = int(self.headers.get("Content-Length") or 0)
        campos = urllib.parse.parse_qs(self.rfile.read(largo).decode("utf-8"))
        f = {k: v[0] for k, v in campos.items()}
        con = db.conectar()
        try:
            if self.path == "/anadir":
                if f.get("artista", "").strip() and f.get("titulo", "").strip():
                    nuevo = db.anadir_disco(con, f["artista"], f["titulo"])
                    db.recuperar_sin_resultados(con, nuevo)  # por si estaba apartado
                    actualizador.pedir(nuevo, nuevo=True)
            elif self.path == "/seguir":
                ids = []
                artista = f.get("artista", "").strip()
                existentes = {(normalizar(d["artista"]), normalizar(d["titulo"])): d
                              for d in con.execute("SELECT artista, titulo FROM discos")}
                for rg in dict.fromkeys(campos.get("rg", [])):
                    titulo = campos.get(f"titulo_{rg}", [""])[0].strip()
                    anio = campos.get(f"anio_{rg}", [""])[0].strip()
                    if not (artista and titulo):
                        continue
                    # Si ya había uno escrito a mano con otras mayúsculas o tildes, se aprovecha ese
                    previo = existentes.get((normalizar(artista), normalizar(titulo)))
                    ids.append(db.anadir_disco(con, previo["artista"] if previo else artista,
                                               previo["titulo"] if previo else titulo, mbid=rg,
                                               anio=int(anio) if re.fullmatch(r"\d{1,4}", anio) else None))
                    db.recuperar_sin_resultados(con, ids[-1])
                if ids:
                    actualizador.pedir(tuple(ids), nuevo=True)
                    return self._volver(f"Siguiendo {len(ids)} disco(s)")
            elif self.path == "/descartar" and f.get("id"):
                fila = con.execute("SELECT disco_id FROM ofertas WHERE id=?", (int(f["id"]),)).fetchone()
                for oferta_id in copias_de(con, int(f["id"])):  # con ella, sus copias iguales ocultas
                    db.descartar_oferta(con, oferta_id)
                return self._volver(disco_id=fila["disco_id"] if fila else None)
            elif self.path == "/recuperar" and f.get("id"):
                db.recuperar_descartadas(con, int(f["id"]))
                return self._volver(disco_id=int(f["id"]))
            elif self.path == "/borrar" and f.get("id"):
                db.borrar_disco(con, int(f["id"]))
            elif self.path == "/borrar_sin_resultados":
                db.borrar_sin_resultados(con)
            elif self.path == "/tiendas":
                marcadas = {CLAVES_TIENDA[c] for c in campos.get("tienda", []) if c in CLAVES_TIENDA}
                antes = db.tiendas_apagadas(con)
                db.apagar_tiendas(con, [t.NOMBRE for t in TIENDAS if t.NOMBRE not in marcadas])
                # Las que se vuelven a marcar se buscan ya: sus resultados pueden estar viejos
                encendidas = [t for t in TIENDAS if t.NOMBRE in antes and t.NOMBRE in marcadas]
                if encendidas and db.hay_discos(con):
                    actualizador.pedir_tiendas(encendidas)
            elif self.path == "/reactivar":
                if f.get("id"):
                    db.recuperar_sin_resultados(con, int(f["id"]))
                    actualizador.pedir(int(f["id"]), nuevo=True)
                else:
                    # Todos los de la lista, y solo esos (no una actualización de todo)
                    ids = tuple(d["id"] for d in db.discos_sin_resultados(con))
                    if ids:
                        db.recuperar_sin_resultados(con)
                        actualizador.pedir(ids, nuevo=True)
            elif self.path == "/tienda_vista" and f.get("tienda"):
                salud.dar_por_vista(con, f["tienda"])
            elif self.path == "/telegram":
                return self._volver(accion_telegram(con, f.get("accion")), pagina="/telegram")
            elif self.path == "/actualizar":
                actualizador.pedir(int(f["id"]) if f.get("id") else None)
            elif self.path == "/parar":
                actualizador.parar()
            self._volver()
        finally:
            con.close()

    def log_message(self, *a):
        pass


def hora_antes(hora, minutos):
    """'00:00', 30 -> '23:30'."""
    h, m = (int(x) for x in hora.split(":"))
    total = (h * 60 + m - minutos) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


DISCOGS_CADA = 300          # segundos entre vueltas de búsqueda de enlaces pendientes
DISCOGS_POR_VUELTA = 20     # como mucho por pasada (cada una cuesta una petición a Discogs)


RYM_CADA = 60                # segundos entre vueltas
RYM_ESPERAS = (2, 5, 15, 30)   # minutos, tras cada vuelta fallida seguida; luego, siempre el último
RYM_POR_VUELTA = 20          # artistas por vuelta (hasta 3 peticiones a MusicBrainz cada uno)
RYM_REINTENTO = timedelta(days=30)   # si MusicBrainz no tenía la página, cuándo volver a mirar


def pendientes_rym(con):
    """Artistas de los que falta averiguar la página: {nombre normalizado: uno de sus discos}."""
    vistos, pendientes = db.enlaces_rym(con), {}
    caduca = (datetime.now() - RYM_REINTENTO).isoformat()
    for d in con.execute("SELECT artista, titulo, mbid FROM discos ORDER BY mbid IS NULL, id").fetchall():
        clave = normalizar(d["artista"])
        url, mirado = vistos.get(clave, (None, ""))
        if clave and not url and mirado < caduca:
            pendientes.setdefault(clave, d)
    return pendientes


def resolver_rym(con=None):
    """Averigua en MusicBrainz la página de Rate Your Music de los artistas que aún no la
    tienen guardada. Se llega al artista por su álbum, para no confundirlo con otro que se
    llame igual; si el álbum no está, por el nombre, solo si no hay dudas. A RYM no se le pide
    nada. Devuelve cuántas páginas nuevas ha guardado."""
    propia = con is None
    con = con or db.conectar()
    try:
        pendientes = pendientes_rym(con)
        nuevos = 0
        for clave, d in list(pendientes.items())[:RYM_POR_VUELTA]:
            try:
                album = d["mbid"] or portadas.id_album(d["artista"], d["titulo"])
                artista = musicbrainz.artista_del_album(album) if album else None
                if not artista:
                    claro = musicbrainz.candidato_claro(musicbrainz.buscar_artistas(d["artista"]))
                    artista = claro["mbid"] if claro else None
                url = musicbrainz.enlace_rym(artista) if artista else None
            except musicbrainz.ErrorMusicBrainz as e:
                if e.codigo not in (400, 404):
                    raise        # sin red o saturado: a la siguiente vuelta
                url = None       # un id que ya no existe: que no frene a los demás
            db.guardar_rym(con, clave, url)
            nuevos += url is not None
        return nuevos
    finally:
        if propia:
            con.close()


class VueltasRym:
    """Las vueltas de resolver_rym. Si MusicBrainz falla (suele ser un 503: está saturado), se espera
    cada vez más antes de insistir, y se cuenta una sola vez en el registro, no en cada intento."""

    def __init__(self):
        self.fallos = 0          # vueltas seguidas que han fallado sin averiguar nada
        self.avisado = False

    @staticmethod
    def _faltan():
        con = db.conectar()
        try:
            return len(pendientes_rym(con))
        finally:
            con.close()

    def vuelta(self):
        """Da una vuelta y devuelve los segundos que hay que esperar hasta la siguiente."""
        antes = self._faltan()
        try:
            nuevos = resolver_rym()
        except Exception as e:
            faltan = self._faltan()
            # Lo averiguado antes del fallo está guardado: si ha avanzado algo, no hace falta esperar más
            self.fallos = 1 if faltan < antes else self.fallos + 1
            if not self.avisado:
                registro.log.info("Enlaces de Rate Your Music: %s. Faltan %d artista(s); se seguirá intentando, "
                                  "cada vez más espaciado", e, faltan)
                self.avisado = True
            return 60 * RYM_ESPERAS[min(self.fallos, len(RYM_ESPERAS)) - 1]
        if self.avisado or nuevos:
            registro.log.info("Enlaces de Rate Your Music nuevos: %d. Faltan %d artista(s)%s", nuevos, self._faltan(),
                              "; MusicBrainz vuelve a responder" if self.avisado else "")
        self.fallos, self.avisado = 0, False
        return RYM_CADA


def rym_de_fondo():
    """Como discogs_de_fondo, para las páginas de Rate Your Music."""
    vueltas = VueltasRym()
    while True:
        try:
            espera = vueltas.vuelta()
        except Exception as e:   # la base ocupada…: que el hilo no se muera
            registro.log.info("AVISO buscando enlaces de Rate Your Music: %s", e)
            espera = RYM_CADA
        threading.Event().wait(espera)


def resolver_discogs(con=None):
    """Busca el enlace al mercado de Discogs de los discos que aún no lo tienen
    guardado: es lo que permite que la portada abra directamente el mercado del
    álbum (shop/list?master=...&formatName=CD) o, si su edición no tiene master,
    el de la edición (sell/release/...). Una petición por disco, con la pausa
    compartida de la API; los que no encajan (o sin token) se quedan para otra
    vuelta. Devuelve cuántos enlaces nuevos ha guardado."""
    if not _discogs.hay_token():
        return 0
    propia = con is None
    con = con or db.conectar()
    try:
        nuevos = 0
        # fetchall: con la lectura abierta durante las peticiones (en plena actualización, minutos),
        # nadie más podría guardar en la base («database is locked»)
        for f in con.execute("SELECT id, artista, titulo FROM discos WHERE id_master IS NULL "
                             "AND id_release IS NULL "
                             f"LIMIT {DISCOGS_POR_VUELTA}").fetchall():
            master, release = _discogs.buscar_discogs(f["artista"], f["titulo"])
            if master:
                db.guardar_master(con, f["id"], master)
                nuevos += 1
            elif release:
                db.guardar_release(con, f["id"], release)
                nuevos += 1
        return nuevos
    finally:
        if propia:
            con.close()


def discogs_de_fondo():
    """Busca los enlaces a Discogs que faltan en segundo plano, cada DISCOGS_CADA
    segundos. Al arrancar limpia poco a poco la lista entera (si se acaba de
    pasar a la versión con este enlace, hay una búsqueda que hacer por disco);
    luego casi nunca queda ninguno y la vuelta es una consulta y fuera."""
    while True:
        try:
            nuevos = resolver_discogs()
            if nuevos:
                registro.log.info("Enlaces de Discogs nuevos: %d", nuevos)
        except Exception as e:
            registro.log.info("AVISO buscando enlaces de Discogs: %s", e)
        threading.Event().wait(DISCOGS_CADA)


def actualizacion_diaria(hora, accion=None):
    """Lanza cada día, a la hora indicada ('09:00'), una actualización de todos los
    discos, como si se pulsara «Actualizar» (o, con accion, lo que se pida).
    Para equipos encendidos siempre (un NAS)."""
    accion = accion or actualizador.pedir_diaria
    from datetime import datetime
    h, m = (int(x) for x in hora.split(":"))
    hecha = None   # fecha de la última actualización lanzada
    while True:
        ahora = datetime.now()
        if (ahora.hour, ahora.minute) >= (h, m) and hecha != ahora.date():
            if hecha is not None or (ahora.hour, ahora.minute) < (h, m + 1):
                # (al arrancar a media mañana no se lanza enseguida: la primera, mañana)
                con = db.conectar()
                try:
                    if db.hay_discos(con):
                        accion()
                finally:
                    con.close()
            hecha = ahora.date()
        threading.Event().wait(30)


def avisos_al_arrancar():
    """Dice dónde están los datos y si hay token de Discogs: si se copian a una
    carpeta equivocada (p. ej. en Docker, fuera de datos/), se ve enseguida."""
    from tiendas import discogs
    con = db.conectar()
    try:
        n = con.execute("SELECT count(*) FROM discos").fetchone()[0]
    finally:
        con.close()
    if n:
        print(f"Datos: {db.DB_PATH} ({n} disco{'s' if n != 1 else ''})")
    else:
        print(f"Datos: {db.DB_PATH} (sin discos; si ya tenías una lista, copia aquí tu cdtracker.db)")
    vendedores = sum(isinstance(v, discogs.TiendaDiscogs) for v in vars(discogs).values())
    origen = discogs.origen_token()
    if origen:
        print(f"Token de Discogs: encontrado en {origen}. Se usan las {vendedores} tiendas de Discogs.")
    else:
        print(f"Token de Discogs: NO encontrado (se busca en {discogs.ARCHIVO_TOKEN}). "
              f"Las {vendedores} tiendas de Discogs no se usarán.")


def servir():
    registro.iniciar(RUTA_REGISTRO)
    limite = registro.subir_limite_ficheros()
    version = os.environ.get("CDTRACKER_VERSION")   # solo en Docker
    registro.log.info("Arranque%s. Datos en %s. Límite de ficheros abiertos: %s",
                      f" de la versión {version}" if version else "", db.DB_PATH, limite or "desconocido")
    copias.al_arrancar()   # antes de abrir la base: abrirla puede adaptarla a la versión nueva
    if HOST in ("0.0.0.0", "::"):
        print(f"Abre http://<dirección de este equipo>:{PUERTO} desde cualquier equipo de tu red  (Ctrl+C para parar)")
    else:
        print(f"Abre http://{HOST}:{PUERTO}  (Ctrl+C para parar)")
    avisos_al_arrancar()
    con = db.conectar()
    try:
        nuevas = tiendas_sin_buscar(con) if db.hay_discos(con) else []
    finally:
        con.close()
    if nuevas:
        print("Buscando tus discos en tiendas nuevas:", ", ".join(t.NOMBRE for t in nuevas))
        actualizador.pedir_tiendas(nuevas)
    hora = os.environ.get("CDTRACKER_ACTUALIZAR_A", "").strip()
    if hora:
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", hora):
            raise SystemExit(f"CDTRACKER_ACTUALIZAR_A debe ser una hora como 09:00 (es «{hora}»)")
        print(f"Actualización automática cada día a las {hora}")
        threading.Thread(target=actualizacion_diaria, args=(hora,), daemon=True).start()
    # Los inventarios de los vendedores pequeños de Discogs se renuevan antes de la actualización diaria
    # (así esta no gasta peticiones en ellos y las búsquedas del día usan una copia reciente)
    try:
        antes = int(os.environ.get("CDTRACKER_INVENTARIOS_ANTES", "60"))
    except ValueError:
        raise SystemExit("CDTRACKER_INVENTARIOS_ANTES debe ser un número de minutos (por defecto, 60)")
    hora_inventarios = hora_antes(hora, antes) if hora else "23:00"
    print(f"Inventarios de Discogs: se renuevan cada día a las {hora_inventarios}")
    threading.Thread(target=actualizacion_diaria, args=(hora_inventarios, lambda: actualizador.pedir_refresco(forzar=True)),
                     daemon=True).start()
    # La copia de seguridad, antes que todo lo de la noche: guarda cómo estaba la base
    hora_copia = hora_antes(hora_inventarios, 5)
    print(f"Copias de seguridad: cada día a las {hora_copia}, en {copias.carpeta()}")
    threading.Thread(target=actualizacion_diaria, args=(hora_copia, copias.hacer_y_registrar), daemon=True).start()
    # El enlace al mercado de Discogs de cada álbum (para la portada y los discos
    # de «Discos sin resultado»): se busca en segundo plano, una vez por disco,
    # y se queda guardado (el master del álbum o, si no tiene, su edición).
    threading.Thread(target=discogs_de_fondo, daemon=True).start()
    threading.Thread(target=rym_de_fondo, daemon=True).start()   # y la página de cada artista en RYM
    pendientes = actualizador.pedir_refresco()   # los que no tienen copia (o es antigua), ya
    if pendientes:
        print(f"Inventarios de Discogs: revisando {pendientes} vendedores")
    servidor = Servidor((HOST, PUERTO), Handler)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb parada.")
    finally:
        servidor.server_close()
