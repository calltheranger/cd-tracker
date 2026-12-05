"""BCore Disc (Barcelona) — WooCommerce, pero distinta de las otras:

- El nombre del producto es solo el título; el artista va en la etiqueta
  ("banda", product_tag).
- El formato está en una clasificación propia, "formato-de-producto"
  (la de https://bcstore.bcoredisc.com/formato-de-producto/cd/). El catálogo
  público de WooCommerce no filtra por ella, pero la API de WordPress sí.
- Muchos discos se venden en varios formatos (CD, LP...) como "variantes":
  el precio y el stock son los de la variante CD.

  Ojo: esos discos con variantes NO tienen el CD en "formato-de-producto";
  solo se sabe que hay CD mirando sus variantes.

Pasos por disco (1 búsqueda y, solo si encuentra algo, 1-2 peticiones más):
 1. /wp-json/wc/store/v1/products?search=<título>          -> todos los formatos
 2. ...?include=<variantes CD>&type=variation              (si hay discos con variantes)
 3. /wp-json/wp/v2/product?include=<ids>                    (los simples: ¿son CD?)
robots.txt no bloquea la API. 2 s entre peticiones.
"""
import html
import json
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://bcstore.bcoredisc.com"
# Términos de "formato-de-producto": cd, 2xcd, 3xcd, cdm (CD single/maxi)
FORMATOS_CD = {7569: "CD", 7578: "2xCD", 7595: "3xCD", 7570: "CDm"}
VALORES_VARIANTE_CD = {"cd", "2xcd", "3xcd", "cdm"}  # cómo aparecen en las variantes


class BCore:
    NOMBRE = "BCore Disc"

    def __init__(self):
        self._ultima_peticion = 0.0

    def _get(self, ruta, params):
        # Su servidor tarda ~2 s en responder: la pausa cuenta desde que empezó la
        # petición anterior (siempre una sola a la vez y ≥2 s entre inicios), para
        # no sumar pausa + respuesta en cada una.
        espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
        if espera > 0:
            time.sleep(espera)
        self._ultima_peticion = time.monotonic()
        url = WEB + ruta + "?" + urllib.parse.urlencode(params, doseq=True)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    # --- pasos ----------------------------------------------------------------
    def _formatos_cd(self, ids):
        """De estos productos simples, cuáles son CD según 'formato-de-producto' (y en qué formato)."""
        if not ids:
            return {}
        datos = self._get("/wp-json/wp/v2/product", {
            "include": ",".join(map(str, ids)), "per_page": 100, "_fields": "id,formato-de-producto"})
        salida = {}
        for p in datos:
            nombres = [FORMATOS_CD[f] for f in p.get("formato-de-producto", []) if f in FORMATOS_CD]
            if nombres:
                salida[p["id"]] = ", ".join(nombres)
        return salida

    def _productos(self, **params):
        return self._get("/wp-json/wc/store/v1/products", {**params, "per_page": 100})

    def _artistas(self, p):
        return [html.unescape(t["name"]) for t in p.get("tags", [])]

    def _coinciden(self, productos, artista, titulo):
        return [p for p in productos
                if any(coincide(artista, titulo, a, html.unescape(p["name"])) for a in self._artistas(p))]

    # --- interfaz común -------------------------------------------------------
    def buscar(self, artista, titulo):
        # 1. El título, en todos los formatos (el CD de los discos con varios
        #    formatos solo se ve en sus variantes, no en "formato-de-producto")
        #    Una sola búsqueda por disco: aquí el nombre del producto es solo el
        #    título (el artista va en las etiquetas), así que se busca el título.
        productos = self._coinciden(self._productos(search=titulo), artista, titulo)

        # 2. Discos con varios formatos: precio y stock de la variante CD
        var_cd = {}
        for p in productos:
            for v in p.get("variations", []):
                valores = {a.get("value", "").lower() for a in v.get("attributes", [])}
                if valores & VALORES_VARIANTE_CD:
                    var_cd[v["id"]] = p["id"]
        variantes = {}
        if var_cd:
            for v in self._productos(include=",".join(map(str, var_cd)), type="variation"):
                variantes.setdefault(var_cd[v["id"]], []).append(v)

        # 3. Discos simples: solo los que la tienda clasifica como CD
        formatos = self._formatos_cd([p["id"] for p in productos if p.get("type") != "variable"])

        salida = []
        for p in productos:
            if p.get("type") == "variable":
                # Sin variante CD disponible: no se devuelve; si ya se seguía,
                # el programa la marcará como agotada con su último precio.
                fuentes = variantes.get(p["id"], [])
            elif p["id"] in formatos:
                fuentes = [p]
            else:
                fuentes = []  # vinilo, casete...
            for f in fuentes:
                precios = f["prices"]
                precio = int(precios["price"]) * 10 ** (2 - int(precios.get("currency_minor_unit", 2)))
                if precio <= 0:
                    continue
                imagenes = p.get("images") or []
                formato = formatos.get(p["id"], "CD")
                salida.append({
                    "tienda": self.NOMBRE,
                    "producto_id": str(f["id"]),
                    "nombre": f"{' / '.join(self._artistas(p))} – {html.unescape(p['name'])}",
                    "url": f.get("permalink") or p["permalink"],
                    "precio": precio,
                    "en_stock": bool(f.get("is_in_stock")),
                    "formato": formato,
                    "sello": None,
                    "imagen": (imagenes[0].get("thumbnail") or imagenes[0].get("src")) if imagenes else None,
                })
        return salida


tienda = BCore()
