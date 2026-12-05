"""ROTOR discos (Madrid) — web propia (Django), la tienda del sello Geometrik.
Electrónica, industrial, experimental, krautrock...

No tiene robots.txt (no pone restricciones). Búsqueda avanzada:
    /catalogo/?action=buscar&buscar=buscar&titulo=<título>   (o &artista=)
Cada resultado es un disco con su artista, título, portada y enlace, y debajo
sus formatos (CD, DOBLE LP, BOX 3xCD + BLU-RAY...), cada uno con precio y
estado de stock. Se quedan los formatos de CD (no los vinilos con CD de regalo).

Se busca por el título y, si no sale el disco, por el artista. 2 s entre
peticiones.
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.rotordiscos.com"
MAX_PAGINAS = 3
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x?\s*)?cds?([^a-z]|$)", re.I)
_ES_VINILO = re.compile(r"\b(\d*x?LP|MLP|vinyl|vinilo|picture)\b|\d+\"", re.I)


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


def _precio(texto):
    m = re.search(r"([\d.]+),(\d{2})", texto or "")
    return int(m[1].replace(".", "")) * 100 + int(m[2]) if m else None


class Rotor:
    NOMBRE = "ROTOR discos"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()

    def _html(self, params):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        url = f"{WEB}/catalogo/?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    @staticmethod
    def _discos(h):
        discos = []
        for bloque in h.split('<li class="item listado">')[1:]:
            autor = re.search(r'<p class="autor">(.*?)</p>', bloque, re.S)
            titulo = re.search(r'<h2>\s*<a href="([^"]+)">(.*?)</a>', bloque, re.S)
            if not titulo:
                continue
            imagen = re.search(r'<div class="imagen">.*?<img src="([^"]+)"', bloque, re.S)
            formatos = []
            for f in bloque.split('<div class="format">')[1:]:
                tipo = re.search(r'<strong class="formatType formato_(\d+)"><span>(.*?)</span>', f, re.S)
                pvp = re.search(r'<div class="pvp">(.*?)</div>', f, re.S)
                estado = re.search(r'<p class="estado [^"]*" title="([^"]*)"', f)
                obj = re.search(r'name="object_id" value="(\d+)"', f)
                if not (tipo and pvp):
                    continue
                formatos.append({
                    "id": obj[1] if obj else f"f{tipo[1]}",
                    "formato": _texto(tipo[2]).rstrip(" :"),
                    "precio": _precio(_texto(pvp[1])),
                    "en_stock": bool(obj) and bool(estado) and "STOCK" in estado[1].upper()
                                and not re.search(r"SIN|AGOTAD|FUERA", estado[1].upper()),
                })
            discos.append({
                "artista": _texto(autor[1]) if autor else "",
                "titulo": _texto(titulo[2]),
                "url": WEB + titulo[1],
                "imagen": WEB + imagen[1] if imagen and imagen[1].startswith("/") else (imagen[1] if imagen else None),
                "formatos": formatos,
            })
        return discos

    def _buscar(self, campo, texto):
        params = {"action": "buscar", "buscar": "buscar", campo: texto}
        discos, pagina = [], 1
        while True:
            h = self._html({**params, "page": pagina} if pagina > 1 else params)
            discos += self._discos(h)
            pagina += 1
            if pagina > MAX_PAGINAS or f"?page={pagina}&" not in h:
                return discos

    def _filtrar(self, discos, artista, titulo):
        salida, vistos = [], set()
        for d in discos:
            if not coincide(artista, titulo, d["artista"], d["titulo"]):
                continue
            for f in d["formatos"]:
                if f["id"] in vistos or not f["precio"] or not _ES_CD.search(f["formato"]) \
                        or _ES_VINILO.search(f["formato"]):
                    continue
                vistos.add(f["id"])
                salida.append({
                    "tienda": self.NOMBRE,
                    "producto_id": f["id"],
                    "nombre": f"{d['artista']} – {d['titulo']}",
                    "url": d["url"],
                    "precio": f["precio"],
                    "en_stock": f["en_stock"],
                    "formato": f["formato"],
                    "sello": None,
                    "imagen": d["imagen"],
                })
        return salida

    def buscar(self, artista, titulo):
        salida = self._filtrar(self._buscar("titulo", titulo), artista, titulo)
        if not salida:
            salida = self._filtrar(self._buscar("artista", artista), artista, titulo)
        return salida


tienda = Rotor()
