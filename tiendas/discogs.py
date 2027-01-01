"""Vendedores de Discogs (Ultra-Local, Espai Recs, Wah Wah,
HDS Colls., Malpais Recs, Piula Discos, Escridiscos, La Conxita,
Devil Recs, Fresno, 10000 Recs, El Ártico,
Carlos Prince, Botxo Recs, Elefant,
La Bomba, Musicom, Black Market,
Sweet Grooves, Recycle Rock, limboman).

Se usa la API oficial de Discogs (api.discogs.com), no la web: sus
condiciones prohíben rastrear las páginas. La API pide un token personal:

  1. Entra en Discogs > Ajustes > Desarrolladores (discogs.com/settings/developers)
  2. Pulsa "Generar nuevo token" y cópialo
  3. Guárdalo en el archivo  discogs_token.txt  junto a cdtracker.py
     (o en la variable de entorno DISCOGS_TOKEN)

Con token, Discogs permite 60 peticiones por minuto (compartidas por todos los
vendedores), así que en cada actualización se elige, por vendedor, lo que
cueste menos peticiones:

- Vendedores pequeños (menos páginas de inventario que discos a buscar): se
  descarga su inventario de CD entero, 100 artículos por petición, y se busca
  en local. Se filtra con q=CD (búsqueda de texto no documentada que devuelve
  los artículos con "CD" en el formato y alguno más); si Discogs dejara de
  aceptarla, solo sería más lento. Discogs sirve como mucho 100 páginas: si hay
  más, el resto se lee en orden inverso (ver _inventario).
- Vendedores grandes: una búsqueda de texto por disco (q=artista título) en su
  inventario. Cuesta una petición por disco, tenga el vendedor 800 o 15.000 CD.
En los dos casos el formato y la coincidencia se comprueban en local.
"""
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import inventarios
from . import USER_AGENT, coincide

API = "https://api.discogs.com"
# Junto a los datos (CDTRACKER_DATOS) o, por defecto, en la carpeta del programa
ARCHIVO_TOKEN = Path(os.environ.get("CDTRACKER_DATOS") or Path(__file__).resolve().parent.parent) / "discogs_token.txt"
PAUSA = 1.1                 # 60 peticiones/minuto como máximo
CACHE_SEGUNDOS = 20 * 60    # el inventario descargado vale para toda una actualización
CACHE_TAMANO_SEGUNDOS = 12 * 3600   # cuántos CD tiene un vendedor: cambia poco, no hace falta preguntarlo en cada búsqueda
INVENTARIO_PAGINAS = 50              # hasta 5.000 CD: el inventario se guarda en la base de datos
INVENTARIO_VALIDEZ = 24 * 3600       # y se renueva cada noche, antes de la actualización diaria
INVENTARIO_GRACIA = 2 * 3600         # margen: mientras se renueva, el anterior sigue valiendo
MAX_PAGINAS = 100          # Discogs no sirve más páginas del inventario de otro vendedor
SOLAPE = 5                 # páginas de más al leer en orden inverso (ver _inventario)
# El límite es por token, no por vendedor: todas las tiendas de Discogs
# comparten la pausa (una petición cada 1,1 s en total).
_ritmo = threading.Lock()
_ultima_peticion = 0.0
_ES_CD = re.compile(r"(^|[\s,])(\d+\s*x\s*)?CD($|[\s,])", re.I)   # CD, 2xCD... pero no CDr


def _recortar(a):
    """Lo que hace falta de un artículo del inventario para buscar y enseñar la oferta (_ofertas)."""
    rel = a.get("release") or {}
    precio = a.get("price") or {}
    return {"id": a["id"], "uri": a.get("uri"), "status": a.get("status", "For Sale"), "condition": a.get("condition"),
            "price": {"value": precio.get("value", 0), "currency": precio.get("currency")},
            "release": {k: rel.get(k) for k in ("format", "artist", "title", "label", "thumbnail")}}


def _token():
    t = os.environ.get("DISCOGS_TOKEN", "").strip()
    if not t and ARCHIVO_TOKEN.is_file():
        t = ARCHIVO_TOKEN.read_text(encoding="utf-8").strip()
    return t


def hay_token():
    return bool(_token())


def origen_token():
    """De dónde sale el token (para avisar al arrancar), o None si no hay."""
    if os.environ.get("DISCOGS_TOKEN", "").strip():
        return "la variable DISCOGS_TOKEN"
    return str(ARCHIVO_TOKEN) if _token() else None


def _limpiar_artista(nombre):
    """Discogs distingue homónimos con '(2)' y marca variantes con '*': 'Cola (3)' -> 'Cola'."""
    return re.sub(r"\s*\(\d+\)$", "", (nombre or "").replace("*", "")).strip()


def _texto_busqueda(artista, titulo):
    """Artista y título sin signos: con '&', '/', ':'... la búsqueda de Discogs
    no encuentra nada ('Sly & the Family Stone ...' da 0)."""
    return " ".join(re.sub(r"[^\w'.]+", " ", f"{artista} {titulo}").split())


def _api(ruta, params):
    """Una petición a la API de Discogs con el token y el ritmo compartidos por
    todos los vendedores (y por la búsqueda del enlace, ver buscar_discogs)."""
    token = _token()
    if not token:
        raise RuntimeError(
            "falta el token de Discogs: créalo en discogs.com/settings/developers "
            f"y guárdalo en {ARCHIVO_TOKEN.name} (junto a cdtracker.py)")
    global _ultima_peticion
    with _ritmo:
        espera = PAUSA - (time.monotonic() - _ultima_peticion)
        if espera > 0:
            time.sleep(espera)
        _ultima_peticion = time.monotonic()
    url = API + ruta + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json",
        "Authorization": f"Discogs token={token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            restantes = r.headers.get("X-Discogs-Ratelimit-Remaining")
            datos = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("Discogs no acepta el token (¿está bien copiado en discogs_token.txt?)") from None
        if e.code == 429:  # límite superado: esperar un minuto y repetir una vez
            e.close()   # sin esperar con la conexión abierta
            time.sleep(60)
            return _api(ruta, params)
        raise
    if restantes is not None and int(restantes) < 3:
        time.sleep(60)  # cerca del límite: dejar que se recupere
    return datos

class TiendaDiscogs:
    def __init__(self, nombre, vendedor):
        self.NOMBRE = nombre
        self.vendedor = vendedor
        self._cache = None
        self._cache_t = 0.0
        self._lock = threading.Lock()
        self._n_discos = None    # discos a buscar en esta actualización (ver preparar)
        self.desde_copia = False  # si la última búsqueda se hizo en la copia guardada
        self._n_items = None     # artículos con CD del vendedor (se recuerda unas horas)
        self._n_items_t = 0.0
        self._por_disco = None   # None = aún sin decidir

    def preparar(self, n_discos):
        """Se llama antes de cada actualización con el número de discos a buscar.
        La primera búsqueda decide qué sale más barato (ver buscar)."""
        with self._lock:
            self._n_discos, self._por_disco = n_discos, None

    def _ruta(self):
        return f"/users/{urllib.parse.quote(self.vendedor)}/inventory"

    def _cache_valida(self):
        return self._cache is not None and time.monotonic() - self._cache_t < CACHE_SEGUNDOS

    def _tamano(self, forzar=False):
        """Artículos con CD del vendedor. Se recuerda unas horas: así cada búsqueda
        cuesta una petición por vendedor en vez de dos."""
        if forzar or self._n_items is None or time.monotonic() - self._n_items_t > CACHE_TAMANO_SEGUNDOS:
            datos = self._get(self._ruta(), {"status": "For Sale", "q": "CD", "per_page": 1})
            self._n_items = (datos.get("pagination") or {}).get("items", 0)
            self._n_items_t = time.monotonic()
        return self._n_items

    def _decidir(self):
        """True si sale más barato buscar disco a disco que descargar el inventario.
        Inventario: una petición por página (más el solape si pasa de 100).
        Disco a disco: una petición por disco."""
        with self._lock:
            if self._por_disco is None:
                if self._cache_valida() or not self._n_discos:
                    self._por_disco = False
                else:
                    paginas = -(-self._tamano() // 100)
                    coste = paginas + (SOLAPE if paginas > MAX_PAGINAS else 0)
                    self._por_disco = self._n_discos < coste
            return self._por_disco

    def _get(self, ruta, params):
        return _api(ruta, params)

    def _descargar(self):
        """Todos los artículos en venta del vendedor. Devuelve (artículos, páginas que tiene)."""
        # Discogs solo deja leer 100 páginas (10.000 artículos) del inventario de
        # otro vendedor: la 101 da 403. Si hay más, se leen las 100 primeras por
        # artista de la A a la Z y lo que falta de la Z a la A. Se ordena por
        # artista y no por fecha de alta porque las tiendas suben lotes enteros
        # a la vez: con tantos empates justo en el corte se perdían ~1.250 de
        # 14.728 en HDS. Por artista solo empata el del corte, y para cubrirlo
        # se leen unas páginas de más.
        ruta = self._ruta()
        articulos = {}

        def leer(orden, hasta):
            pagina, pags = 1, 1
            while pagina <= min(hasta, MAX_PAGINAS):
                datos = self._get(ruta, {"status": "For Sale", "q": "CD", "per_page": 100, "page": pagina,
                                         "sort": "artist", "sort_order": orden})
                for a in datos.get("listings", []):
                    articulos[a["id"]] = a
                pags = (datos.get("pagination") or {}).get("pages", 1)
                if pagina >= pags:
                    break
                pagina += 1
            return pags

        pags = leer("asc", MAX_PAGINAS)
        if pags > MAX_PAGINAS:
            leer("desc", pags - MAX_PAGINAS + SOLAPE)
        return list(articulos.values()), pags

    def _inventario(self):
        """Todos los artículos en venta del vendedor (con caché de unos minutos)."""
        with self._lock:
            if self._cache_valida():
                return self._cache
            self._cache, pags = self._descargar()
            self._cache_t = time.monotonic()
            if self._cache and pags <= INVENTARIO_PAGINAS:   # ya descargado: se guarda para las próximas búsquedas
                self._guardar_inventario(self._cache)
            return self._cache

    def _guardar_inventario(self, articulos):
        cds = [_recortar(a) for a in articulos if _ES_CD.search((a.get("release") or {}).get("format") or "")]
        inventarios.guardar(self.vendedor, len(articulos), cds)
        return len(cds)

    def clasificar_inventario(self):
        """Mira cuántos CD tiene el vendedor (una petición). True si se guardará su inventario (pequeño);
        False si no: los vacíos y los grandes se buscan disco a disco, siempre en directo (un vendedor
        sin CD puede volver a tenerlos), y se apunta que se han mirado."""
        n = self._tamano(forzar=True)
        if n == 0 or -(-n // 100) > INVENTARIO_PAGINAS:
            inventarios.guardar(self.vendedor, n, None)
            return False
        return True

    def tiene_inventario(self):
        return inventarios.tiene_copia(self.vendedor)

    def refrescar_inventario(self, forzar_tamano=True):
        """Descarga y guarda el inventario si el vendedor es pequeño (hasta INVENTARIO_PAGINAS páginas).
        Devuelve los CD guardados o None si no se guarda. forzar_tamano=False aprovecha el tamaño
        que se acaba de mirar (clasificar_inventario)."""
        n = self._tamano(forzar=forzar_tamano)
        if n == 0 or -(-n // 100) > INVENTARIO_PAGINAS:
            inventarios.guardar(self.vendedor, n, None)
            return None
        articulos, _ = self._descargar()
        return self._guardar_inventario(articulos)

    def inventario_vencido(self):
        f = inventarios.fecha(self.vendedor)
        return f is None or time.time() - f >= INVENTARIO_VALIDEZ

    def _inventario_guardado(self):
        """El inventario guardado, si es de hace menos de un día (y un margen); si no, None."""
        fila = inventarios.leer(self.vendedor)
        if fila and fila[2] is not None and time.time() - fila[0] < INVENTARIO_VALIDEZ + INVENTARIO_GRACIA:
            return fila[2]
        return None

    def buscar(self, artista, titulo):
        guardado = self._inventario_guardado()
        self.desde_copia = guardado is not None   # lo lee cdtracker para el resumen de la búsqueda
        if guardado is not None:
            return self._ofertas(guardado, artista, titulo)   # sin gastar peticiones
        if self._decidir():
            # Búsqueda de texto en el inventario del vendedor (la misma que su web)
            datos = self._get(self._ruta(), {"status": "For Sale", "q": _texto_busqueda(artista, titulo), "per_page": 100})
            articulos = datos.get("listings", [])
        else:
            articulos = self._inventario()
        return self._ofertas(articulos, artista, titulo)

    def _ofertas(self, articulos, artista, titulo):
        salida = []
        for a in articulos:
            rel = a.get("release") or {}
            if not _ES_CD.search(rel.get("format") or ""):
                continue
            art = _limpiar_artista(html.unescape(rel.get("artist") or ""))
            tit = html.unescape(rel.get("title") or "")
            if not coincide(artista, titulo, art, tit):
                continue
            precio = a.get("price") or {}
            if (precio.get("currency") or "EUR") != "EUR":
                continue  # solo se comparan precios en euros
            estado = a.get("condition") or ""
            # "Mint (M)" -> "M": más corto para la columna de formato
            corto = re.search(r"\(([^)]+)\)", estado)
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": str(a["id"]),
                "nombre": f"{art} – {tit}",
                "url": a.get("uri") or f"https://www.discogs.com/sell/item/{a['id']}",
                "precio": round(float(precio.get("value", 0)) * 100),
                "en_stock": a.get("status", "For Sale") == "For Sale",
                "formato": (rel.get("format") or "CD") + (f" · {corto[1] if corto else estado}" if estado else ""),
                "sello": (rel.get("label") or None) if isinstance(rel.get("label"), str) else None,
                "imagen": rel.get("thumbnail") or None,
            })
        return salida


ultralocal = TiendaDiscogs("Ultra-Local", "ultralocal")
espai = TiendaDiscogs("Espai Recs", "ESPAIRECORDS")
wahwah = TiendaDiscogs("Wah Wah", "WahWahRecords")
hds = TiendaDiscogs("HDS Colls.", "HDS-COLLECTORS")
malpais = TiendaDiscogs("Malpais Recs", "Malpais")
piula = TiendaDiscogs("Piula Discos", "Piula")
escridiscos = TiendaDiscogs("Escridiscos", "Escridiscos")
conxita = TiendaDiscogs("La Conxita", "laconxitarecords")
devil = TiendaDiscogs("Devil Recs", "DEVILRECORDS")
fresno = TiendaDiscogs("Fresno", "FRESNO-MALLORCA")
diezmil = TiendaDiscogs("10000 Recs", "10000Records")
artico = TiendaDiscogs("El Ártico", "ElArticoDiscos")
carlosprince = TiendaDiscogs("Carlos Prince", "CarlosPrince")
botxo = TiendaDiscogs("Botxo Recs", "Botxo")
elefant = TiendaDiscogs("Elefant", "ElefantRecords")
labomba = TiendaDiscogs("La Bomba", "labombarecords1")
musicom = TiendaDiscogs("Musicom", "musicom.es")
blackmarket = TiendaDiscogs("Black Market", "Black.Market.Records")
sweetgrooves = TiendaDiscogs("Sweet Grooves", "SweetGroovesrecords")
recyclerock = TiendaDiscogs("Recycle Rock", "RecycleRockShop")
limboman = TiendaDiscogs("limboman", "limboman")
lostracks = TiendaDiscogs("Lostracks", "lostracks")
flexidiscos = TiendaDiscogs("Flexidiscos", "flexidiscos")
tapiman = TiendaDiscogs("Tapiman", "Tapiman")
trivial = TiendaDiscogs("Trivial Recs", "TrivialRecords")
bcncity = TiendaDiscogs("BCN City Recs", "Barcelonacitycds")
erlantzgur = TiendaDiscogs("Erlantzgur", "Erlantzgur")
runaway = TiendaDiscogs("Runaway Recs", "runawaydiscos")
cdloko = TiendaDiscogs("CDLOKO", "CDLOKO")
crazygreat = TiendaDiscogs("Crazy Great", "CrazyGreatRecords")
balasch = TiendaDiscogs("David Balasch", "davidbalasch")
mm8 = TiendaDiscogs("8mm (Discogs)", "BarcelonaReListen")
bcstore = TiendaDiscogs("BCore (Discogs)", "BCORE-MAILORDER")
bettertimes = TiendaDiscogs("Better Times", "Bettertimes")
collectors82 = TiendaDiscogs("CI1982", "Collectorsitems1982")
giradiscos = TiendaDiscogs("Giradiscos", "acidmamma")
hamelyn = TiendaDiscogs("Hamelyn", "hamelyntech")
firadisc = TiendaDiscogs("Firadisc", "FIRADISC")
picolisto = TiendaDiscogs("Picolisto", "Picolisto1")
shangrilaa = TiendaDiscogs("shangrilaa", "shangrilaa")
asfalto = TiendaDiscogs("Asfalto", "Asfalto")
munsterama = TiendaDiscogs("Munsterama", "MUNSTERAMA")
rosebud = TiendaDiscogs("Rosebud Recs", "Rosebud-Records")
estrobista = TiendaDiscogs("Estrobista", "Estrobista")
elgatoandaluz = TiendaDiscogs("elgatoandaluz", "elgatoandaluz")
unclugarrot = TiendaDiscogs("Unclugarrot", "Unclugarrot")
sanchonomicon = TiendaDiscogs("sanchonomicon", "sanchonomicon")
babel = TiendaDiscogs("Discos Babel", "Discosbabel-oeste")
nanocanas = TiendaDiscogs("Nano Cañas", "nanocanas")
artabro = TiendaDiscogs("Artabro", "Artabro")
bebsi = TiendaDiscogs("Bebsi", "Bebsi")
dentaku = TiendaDiscogs("dentaku", "dentaku")
totemtanz = TiendaDiscogs("TotemTanz", "TotemTanz")
ngc891 = TiendaDiscogs("ngc891", "ngc891")
rlazaro = TiendaDiscogs("RLazaro Discos", "RLazaroDiscos")
rab751 = TiendaDiscogs("RAB-751", "RAB-751")
tandori55 = TiendaDiscogs("Tandori55", "Tandori55")
delta = TiendaDiscogs("Delta Recs", "TurnOntheMusic")
debonair79 = TiendaDiscogs("Debonair79", "Debonair79")
gramola = TiendaDiscogs("La Gramola", "GRAMOLO")
vinilmaniak = TiendaDiscogs("Vinilmaniak", "Vinilmaniak")
arquimax = TiendaDiscogs("arquimax", "arquimax")
haole = TiendaDiscogs("haole_redux", "haole_redux")
planetes = TiendaDiscogs("Planetes", "Planetes")
ziggy = TiendaDiscogs("Ziggy Discos", "ziggy_discos")
galleta = TiendaDiscogs("La Galleta", "GALLETAMUSICSHOP")
cristina = TiendaDiscogs("Cristina Recs", "CristinaRecords")
vinilvintage = TiendaDiscogs("Vinil Vintage", "VINILVINTAGE")
rookie = TiendaDiscogs("_rookie_", "_rookie_")
x4d = TiendaDiscogs("X4D Recs", "X4D_Records")
mudo = TiendaDiscogs("mudo", "mudo")
jcprichart = TiendaDiscogs("jcprichart", "jcprichart")
davebuzzo = TiendaDiscogs("davebuzzo", "davebuzzo")
elmerkogan = TiendaDiscogs("elmerkogan", "elmerkogan")
acumulador = TiendaDiscogs("El Acumulador", "el-acumulador")
iloviu = TiendaDiscogs("I Loviu Recs", "ILOVIURECORDS.ES")
dubbyr = TiendaDiscogs("Dubby_R", "Dubby_R")
polyrock = TiendaDiscogs("Poly Rock", "Polyrockers")
jordimaniac = TiendaDiscogs("Jordi Maniac", "Jordimaniac")
andergraun = TiendaDiscogs("Andergraun", "Andergraun")
discobel = TiendaDiscogs("Discobel", "discobel")
rantamplin = TiendaDiscogs("Rantamplin", "rantamplin")
davizzz = TiendaDiscogs("davizzz", "davizzz")
liquidator = TiendaDiscogs("Liquidator", "liquidatormusic")
plactron = TiendaDiscogs("plactron", "plactron")
floodzoog = TiendaDiscogs("floodzoog", "floodzoog")
jesuscatalan = TiendaDiscogs("Jesús Catalán", "jesuscatalan")
tinpop = TiendaDiscogs("Tinpop", "TINPOP")
lamalinche = TiendaDiscogs("La Malinche", "josemy2")
o72 = TiendaDiscogs("O72", "O72")
lamusicalia = TiendaDiscogs("La Musicalia", "lamusicalia")
auntiemo = TiendaDiscogs("Auntie Mo", "Auntie-Mo")
akasawa = TiendaDiscogs("Akasawa", "akasawa")


def buscar_discogs(artista, titulo):
    """El enlace de Discogs del álbum: una búsqueda de ediciones en la API
    (type=release) y, de los resultados, la primera cuyo artista y título encajan
    (con coincide, la misma regla que para las ofertas). De esa edición sale el
    enlace al mercado: si pertenece a un master, su id (el mercado del álbum,
    las copias en CD de todas sus ediciones); si no tiene master (muchas
    ediciones sueltas no lo tienen), el id de la propia edición (el mercado de
    esa edición). Sirve para que la portada y los discos de «Búsquedas sin
    resultado» abran el mercado de Discogs (web.resolver_discogs la llama una
    vez por disco y lo guarda para siempre).
    Devuelve (id_master, id_edicion): uno de los dos con id y el otro None; o
    (None, None) si no hay token, si la búsqueda falla o si nada encaja — nunca
    lanza, porque la web sigue funcionando sin él, y en ese caso el enlace lleva
    a la búsqueda de Discogs y se volverá a intentar luego."""
    if not hay_token():
        return None, None
    try:
        datos = _api("/database/search", {"q": _texto_busqueda(artista, titulo), "type": "release", "per_page": 5})
    except Exception:
        return None, None
    for r in datos.get("results") or []:
        if r.get("type") != "release" or not r.get("id"):
            continue
        art, _, tit = (r.get("title") or "").partition(" - ")
        if art and tit and coincide(artista, titulo, art.strip(), tit.strip()):
            master = int(r["master_id"]) if r.get("master_id") else None
            return master, (None if master else int(r["id"]))
    return None, None
