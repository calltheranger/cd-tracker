"""Disco 100 (Barcelona). No es WooCommerce: su web (Nuxt) pide los datos a un
servidor interno, pero las páginas llegan ya montadas con los datos dentro,
en un bloque JSON (__NUXT_DATA__). Se leen de ahí.

- Búsqueda:  /busqueda?search=<texto>&frm_frt_id=0&prd_formats=2   (2 = CD)
  Da artista, título, precio con IVA, imagen... pero no el stock.
- Ficha:     /producto/<id>/<slug>   trae el stock (stc_stock) y el sello.
  Solo se pide la ficha de los CDs que coinciden con un disco de tu lista.

No tiene robots.txt (no pone restricciones). Igualmente: 2 s entre peticiones.
"""
import json
import re
import time
import urllib.parse
import urllib.request

from . import PAUSA_SEGUNDOS, USER_AGENT, coincide

WEB = "https://www.disco100.com"
FORMATO_CD = 2
POR_PAGINA = 50


def _entero(valor):
    """La tienda a veces da los números como texto ('2'); None si no hay número."""
    try:
        return int(float(valor))
    except (TypeError, ValueError):
        return None


class Disco100:
    NOMBRE = "Disco 100"

    def __init__(self):
        self._ultima_peticion = 0.0

    # --- peticiones -------------------------------------------------------
    def _html(self, ruta):
        # La pausa cuenta desde que empezó la petición anterior (siempre una sola a
        # la vez y ≥2 s entre inicios): así no se suma pausa + tiempo de respuesta.
        espera = PAUSA_SEGUNDOS - (time.monotonic() - self._ultima_peticion)
        if espera > 0:
            time.sleep(espera)
        self._ultima_peticion = time.monotonic()
        req = urllib.request.Request(WEB + ruta, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")

    # --- datos de Nuxt ------------------------------------------------------
    @staticmethod
    def _datos(html):
        """Devuelve los objetos que tienen 'prd_id', ya resueltos a dicts normales."""
        m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            raise ValueError("la página no trae datos (__NUXT_DATA__); puede que hayan cambiado la web")
        arr = json.loads(m[1])

        # Formato "devalue": cada valor es el índice de otro elemento de la lista.
        def res(i, prof=0):
            if not isinstance(i, int) or i < 0 or prof > 12:
                return None
            v = arr[i]
            if isinstance(v, dict):
                return {k: res(j, prof + 1) for k, j in v.items()}
            if isinstance(v, list):
                if v and isinstance(v[0], str):  # ["Reactive", i], ["Set", ...], etc.
                    return res(v[1], prof + 1) if len(v) > 1 else None
                return [res(j, prof + 1) for j in v]
            return v

        return [res(i) for i, x in enumerate(arr) if isinstance(x, dict) and "prd_id" in x and "prd_price" in x]

    def _buscar_pagina(self, texto, pagina=1):
        params = {"search": texto, "frm_frt_id": 0, "prd_formats": FORMATO_CD}
        if pagina > 1:
            params["page"] = pagina
        html = self._html("/busqueda?" + urllib.parse.urlencode(params))
        total = re.search(r"Se han encontrado\s*(?:<[^>]*>\s*)*(\d+)", html)
        return self._datos(html), int(total[1]) if total else 0

    def _coincidencias(self, artista, titulo):
        """Productos que coinciden con el disco. Se busca por el artista: la tienda
        a veces escribe el título de otra forma ('You make me skin on linen' por
        'You Made Me / Skin on Linen') y entonces buscar el título no da nada.
        Normalmente es una sola petición; solo si el artista tiene más discos
        de los que caben en la primera página (Sleep, Girls...) se busca además
        artista + título."""
        productos, total = self._buscar_pagina(artista, 1)
        if total > len(productos):
            productos += self._buscar_pagina(f"{artista} {titulo}", 1)[0]
        vistos, salida = set(), []
        for p in productos:
            if p["prd_id"] in vistos:
                continue
            vistos.add(p["prd_id"])
            if coincide(artista, titulo, p.get("prf_name") or "", p.get("prd_name") or ""):
                salida.append(p)
        return salida

    # --- interfaz común -----------------------------------------------------
    def buscar(self, artista, titulo):
        productos = self._coincidencias(artista, titulo)
        return [self._oferta(p) for p in productos]

    def _oferta(self, p):
        ruta = f"/producto/{p['prd_id']}/{p.get('slug') or ''}"
        ficha = next((x for x in self._datos(self._html(ruta)) if x["prd_id"] == p["prd_id"]), {})
        stock = _entero(ficha.get("stc_stock"))
        preventa = bool(_entero(p.get("preventa")))
        formatos = ", ".join(f.get("frm_name", "") for f in (p.get("frm_formats") or []) if f) or "CD"
        cantidad = _entero(ficha.get("prd_forms_qty")) or 1
        if cantidad > 1:
            formatos = f"{cantidad}{formatos}"
        sello = ficha.get("lbl_label")
        if isinstance(sello, dict):
            sello = sello.get("lbl_name")
        imagenes = p.get("prd_images") or []
        return {
            "tienda": self.NOMBRE,
            "producto_id": str(p["prd_id"]),
            "nombre": f"{p.get('prf_name')} – {p.get('prd_name')}",
            "url": WEB + ruta,
            "precio": round(float(p["prd_price"]) * 100),  # ya incluye IVA
            # Si la ficha no dice nada del stock, se da por disponible (aparece en la búsqueda)
            "en_stock": preventa or stock is None or stock > 0,
            "formato": formatos + (" (preventa)" if preventa else ""),
            "sello": sello if isinstance(sello, str) and sello else None,
            "imagen": imagenes[0] if imagenes and isinstance(imagenes[0], str) else None,
        }


tienda = Disco100()
