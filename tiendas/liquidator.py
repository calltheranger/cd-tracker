"""Liquidator Music (Madrid) — PrestaShop 1.7. Ska, reggae, soul, punk.

Su robots.txt prohíbe el buscador (search_query, controller=search) y los
parámetros ?n= y ?p=, pero no las categorías ni pasar de página con ?page=.
Los CDs están en 5 secciones (una por estilo), unos 820 en total: se
descargan enteras (20 por página, unas 42 peticiones) una vez por
actualización y se busca en local.

Se piden en JSON (como hace la propia web al pasar de página). Cada producto
trae título, precio con IVA, imagen y botón de carrito (sin botón = «Fuera de
stock»); el artista, el formato y el sello van en su tarjeta HTML.
2 s entre peticiones.
"""
import html
import json
import re
import threading
import time
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.liquidatormusic.com/tienda/es"
SECCIONES_CD = ["11-ska-rocksteady-reggae-60s-cd", "21-ska-actual-cd", "31-reggae-roots-dub-ragga-rockers-cd",
                "41-soul-mod-latin-60s-cd", "51-punk-oi-hc-psycho-cd"]
CACHE_SEGUNDOS = 20 * 60
MAX_PAGINAS = 60   # por sección, por si acaso
_ES_CD = re.compile(r"(^|[^a-z])(\d+\s*x\s*)?cd([^a-z]|$)", re.I)


def _texto(fragmento):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", fragmento)).split())


class Liquidator:
    NOMBRE = "Liquidator Music"

    def __init__(self):
        self._ultima_peticion = 0.0
        self._ritmo = threading.Lock()
        self._lock = threading.Lock()
        self._todos, self._todos_t = None, 0.0

    def _json(self, url):
        with self._ritmo:
            espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
            if espera > 0:
                time.sleep(espera)
            self._ultima_peticion = time.monotonic()
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT, "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    @staticmethod
    def _productos(d):
        tarjetas = {}
        for t in (d.get("rendered_products") or "").split('js-product-miniature"')[1:]:
            pid = re.search(r'data-id-product="(\d+)"', t)
            if pid:
                texto = _texto(t)
                campos = {}
                for campo in ("Formato", "Sello", "Artista"):
                    m = re.search(rf"{campo}:\s*(.*?)(?=\s*(?:Formato|Sello|Artista):|\s+[\d.,]+\s*€|$)", texto)
                    campos[campo] = m[1].strip() if m else ""   # vacío si la tienda no lo rellena
                tarjetas[pid[1]] = campos
        salida = []
        for p in d.get("products") or []:
            pid = str(p.get("id_product"))
            t = tarjetas.get(pid, {})
            cover = p.get("cover") or {}
            imagen = ((cover.get("bySize") or {}).get("home_default") or {}).get("url") if isinstance(cover, dict) else None
            salida.append({
                "id": pid,
                "titulo": html.unescape(p.get("name") or ""),
                "artista": t.get("Artista", ""),
                "formato": t.get("Formato", ""),
                "sello": t.get("Sello") or None,
                "precio": round(float(p.get("price_amount") or 0) * 100),
                "en_stock": bool(p.get("add_to_cart_url")),
                "url": p.get("url") or p.get("link"),
                "imagen": imagen,
            })
        return salida

    def _catalogo(self):
        with self._lock:
            if self._todos is None or time.monotonic() - self._todos_t > CACHE_SEGUNDOS:
                todos = {}
                for seccion in SECCIONES_CD:
                    pagina = 1
                    while True:
                        url = f"{WEB}/{seccion}" + (f"?page={pagina}" if pagina > 1 else "")
                        d = self._json(url)
                        for p in self._productos(d):
                            todos[p["id"]] = p
                        paginas = (d.get("pagination") or {}).get("pages_count") or 1
                        if pagina >= min(paginas, MAX_PAGINAS):
                            break
                        pagina += 1
                self._todos, self._todos_t = list(todos.values()), time.monotonic()
            return self._todos

    def buscar(self, artista, titulo):
        salida = []
        for p in self._catalogo():
            if not p["precio"] or not _ES_CD.search(p["formato"] or "CD"):
                continue
            if not coincide(artista, titulo, p["artista"], p["titulo"]):
                continue
            salida.append({
                "tienda": self.NOMBRE,
                "producto_id": p["id"],
                "nombre": f"{p['artista']} – {p['titulo']}",
                "url": p["url"],
                "precio": p["precio"],
                "en_stock": p["en_stock"],
                "formato": p["formato"] or "CD",
                "sello": p["sello"],
                "imagen": p["imagen"],
            })
        return salida


tienda = Liquidator()
