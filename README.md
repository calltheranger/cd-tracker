# CD Tracker

Tracker de CDs en tiendas de discos independientes españolas. Apuntas los discos que buscas y CD Tracker los busca en unas 40 tiendas: tiendas con web propia (Revólver, Discmedi, Bloody Mary, Tremolo…) y tiendas que venden en Discogs (El Ártico, La Bomba, limboman…). Muestra en qué tiendas está cada disco, la edición, si queda stock y el precio, ordenado por precio (primero lo que tiene stock), y vigila los cambios de precio y de stock en cada actualización.

Es una web local y privada: funciona en tu ordenador (http://127.0.0.1:8765), sin cuentas ni servidores externos, y solo necesita Python 3 (sin dependencias). Visita las tiendas con calma (al menos 2 s entre peticiones a cada una) y respetando su robots.txt.

El programa y su carpeta se siguen llamando `cdtracker`:

```bash
python3 cdtracker.py web                 # web local en http://127.0.0.1:8765
python3 cdtracker.py importar discos.txt # añade discos desde un archivo (ver discos.ejemplo.txt)
python3 cdtracker.py actualizar          # busca precios de todos los discos
```

Actualización diaria automática (cron, a las 9:00):

```
0 9 * * * cd /ruta/a/cdtracker && python3 cdtracker.py actualizar >> actualizar.log 2>&1
```

- Los datos se guardan en `cdtracker.db` (SQLite).
- Los iconos de la pestaña y los marcadores están en `iconos/` (generados una vez con Pillow; la app no lo necesita).
- La base de datos guarda un punto cada vez que cambia el precio o el stock de una edición (la web solo muestra el último).
- En la web, «Buscar en N de M tiendas» permite desmarcar tiendas: no se buscan (tampoco con `actualizar` desde la terminal) y sus resultados no se muestran. Al volver a marcar una, se busca en ella enseguida.
- Un disco que, buscado en todas las tiendas (sin que ninguna falle), no da ningún resultado sale de la lista y deja de buscarse al actualizar. Queda en «Búsquedas sin resultado», al final de la página, desde donde se puede volver a añadir (se busca otra vez; si sigue sin salir nada, vuelve ahí). Los discos que sí tuvieron resultados y ahora están agotados siguen en la lista.
- Al arrancar la web, si hay tiendas nuevas (en las que aún no se han buscado tus discos), se buscan solas en segundo plano, solo en esas tiendas.
- Ultra-Local Records, Espai Records, Wah Wah Records, HDS Collectors, Malpais Records, Piula Discos, Escridiscos, La Conxita, Devil Records, Fresno, 10000 Records, El Ártico Discos, Carlos Prince, Botxo Records, Elefant Records, La Bomba Records, MUSICOM, Black Market Records, Sweet Grooves Records, RecycleRockShop y limboman (vendedores de Discogs): necesitan un token personal de Discogs. Créalo en https://www.discogs.com/settings/developers ("Generar nuevo token") y guárdalo, solo el token, en un archivo `discogs_token.txt` en esta carpeta. Sin token, estas tiendas no se usan. Para añadir otro vendedor de Discogs, añade una línea como `espai = TiendaDiscogs("Espai Records", "ESPAIRECORDS")` en `tiendas/discogs.py` y ponla en `TIENDAS`. En cada actualización, de los vendedores pequeños se descarga el inventario de CD entero y en los grandes se hace una búsqueda por disco, lo que suponga menos peticiones (Discogs permite 60 por minuto). Los precios de Discogs no incluyen el envío.
- Tiendas: Revólver Records, Egebotiga, Disco 100, BCore Disc, Jazz Messengers, Discmedi Blau, Alta Fidelidad, La Metralleta, Nakasha Discos, Discos Comix, Discos Marcapasos, Don Disco, Tremolo Discos, Liquidator Music, Vinylora, Four Skulls, Supersonic Discos, Bloody Mary y ROTOR discos, en `tiendas/`. ROTOR (electrónica, industrial, experimental) tiene web propia: se usa su búsqueda avanzada por título y, si no sale, por artista; cada disco lista sus formatos con precio y stock, y se quedan los de CD (ver `tiendas/rotor.py`). Bloody Mary tiene tienda propia: se usa su buscador (por el título y, si no sale, por el artista); solo lista lo que está a la venta y no tiene página por disco, así que el enlace lleva a su tienda (ver `tiendas/bloodymary.py`). Supersonic es Shopify y se busca como Nakasha, con su buscador, una petición por disco (ver `tiendas/supersonic.py`). En Four Skulls (WooCommerce) muchos discos se venden en CD y vinilo como un solo producto con variantes: se toman el precio y el stock de la variante CD (ver `tiendas/fourskulls.py`). Vinylora (WooCommerce) pide en su robots.txt 10 s entre peticiones y se respeta, así que es la tienda más lenta (unos 10-20 s por disco); los CDs de segunda mano se marcan en el formato (ver `tiendas/vinylora.py`). Liquidator no deja usar su buscador (robots.txt): se descargan sus 5 secciones de CD enteras (unos 800, ~1,5 minutos) una vez por actualización (ver `tiendas/liquidator.py`). De Tremolo (WooCommerce, unos 550 CDs) se descarga la categoría de CD entera una vez por actualización, porque su buscador solo encuentra la frase exacta (ver `tiendas/tremolo.py`). Don Disco (PrestaShop) no tiene ficha técnica: el artista y el formato se sacan del nombre del producto (ver `tiendas/dondisco.py`). Discos Marcapasos tiene web propia: se lee la tabla de resultados de su buscador (ver `tiendas/marcapasos.py`). Discos Comix es WooCommerce con todos los formatos en una categoría: se filtra por su atributo de formato (CD) al buscar, y el estado del disco y la funda se muestra en el formato (ver `tiendas/discoscomix.py`). Nakasha es Shopify: se usa su buscador, una petición por disco, porque el listado completo responde «demasiadas peticiones» (ver `tiendas/nakasha.py`). La Metralleta (Odoo, sobre todo segunda mano) se busca en su web y se abre la ficha de cada CD que coincide para saber el estado del ejemplar, que se muestra en el formato (ver `tiendas/lametralleta.py`). Alta Fidelidad es WooCommerce con los CDs repartidos en subcategorías (también de segunda mano, que se marcan en el formato; ver `tiendas/altafidelidad.py`). Discmedi no deja usar su buscador (robots.txt): se usa el filtro de artista de su catálogo, solo para tus artistas (ver `tiendas/discmedi.py`). Jazz Messengers no deja usar su buscador (robots.txt): se lee su mapa del sitio y solo se abren las fichas de tus artistas (ver `tiendas/jazzmessengers.py`). Disco 100 no es WooCommerce: se leen los datos que trae cada página (ver `tiendas/disco100.py`). BCore es WooCommerce pero con el artista en las etiquetas, el formato en una clasificación propia y los CDs de discos con varios formatos como variantes (ver `tiendas/bcore.py`). Para añadir otra tienda WooCommerce, copia `egebotiga.py`, cambia la web, el id de su categoría de CD y cómo separa artista y título, y añádela a `TIENDAS` en `tiendas/__init__.py`.

## Cómo añadir una tienda tú mismo

Cada tienda es un archivo en `tiendas/` con una función `buscar(artista, titulo)`. Para añadir una hay que hacer tres cosas: crearla, registrarla en `tiendas/__init__.py` y reiniciar la web. Al arrancar, la web busca sola todos tus discos en la tienda nueva.

Antes de nada, mira el `robots.txt` de la tienda (`https://LA-TIENDA/robots.txt`). Si prohíbe lo que vas a usar (`/wp-json/`, el buscador, etc.) o la web pide un captcha, mejor no añadirla.

### Registrar la tienda (vale para todos los casos)

En `tiendas/__init__.py`:

1. Si es un archivo nuevo, añádelo a la línea `from . import ...` (en orden alfabético): `from . import altafidelidad, ..., nuevatienda, ...`
2. Añádela a la lista `TIENDAS = [...]` como `nuevatienda.tienda`. Los vendedores de Discogs van en la lista `TIENDAS += [...]`, como `discogs.nuevo`.
3. Añade su ciudad en `CIUDADES` y su web en `WEBS`, con **el mismo nombre** que tiene la tienda (el `nombre=` o `NOMBRE`):
   ```python
   CIUDADES = {
       ...
       "Nueva Tienda": "Valencia",
   }
   WEBS = {
       ...
       "Nueva Tienda": "https://nuevatienda.com/categoria-producto/cd/",
   }
   ```

Después, para la web en la terminal con `Ctrl+C` y arráncala otra vez con `python3 cdtracker.py web`. Si hay un error de escritura (una coma o unas comillas de menos), saldrá ahí al arrancar, con el archivo y la línea.

### Caso 1: un vendedor de Discogs

Es lo más fácil. Hace falta el token de Discogs (ver arriba). Su dirección es del tipo `https://www.discogs.com/seller/NOMBRE/profile`.

1. Al final de `tiendas/discogs.py`, junto a los demás, añade:
   ```python
   nuevo = TiendaDiscogs("Nombre que quieres ver", "NOMBRE")
   ```
   `NOMBRE` se copia tal cual de la dirección (respetando mayúsculas), y `nuevo` es un nombre corto cualquiera, sin espacios ni acentos.
2. En `tiendas/__init__.py` añade `discogs.nuevo` a la lista `TIENDAS += [discogs.ultralocal, ...]`.
3. En `CIUDADES` pon su ciudad, y en `WEBS` copia la línea de Escridiscos: `"Nombre que quieres ver": _DISCOGS.format("NOMBRE"),`.
4. Reinicia la web.

### Caso 2: una tienda WooCommerce (WordPress)

**¿Es WooCommerce?** Abre en el navegador:

```
https://LA-TIENDA/wp-json/wc/store/v1/products/categories?per_page=100
```

Si ves un texto con muchos `"id"`, `"name"`, `"slug"`, lo es. Busca la categoría de los CDs (por ejemplo `"name":"CD"`) y apunta su `id` (un número).

**¿Cómo escribe los nombres?** Mira unos cuantos CDs (cambia `ID` por el número de antes):

```
https://LA-TIENDA/wp-json/wc/store/v1/products?category=ID&per_page=5
```

Fíjate en los `"name"`. Lo normal es «Artista – Título», y entonces sirve tal cual la plantilla de abajo. Si escribe el título primero, o mezcla los dos órdenes, usa la de `tiendas/tremolo.py`, que prueba las dos lecturas. Si usa comillas como `Artista «Título» CD`, copia `tiendas/egebotiga.py`.

**Crea el archivo**, por ejemplo `tiendas/nuevatienda.py` (en minúsculas, sin espacios ni acentos):

```python
"""Nueva Tienda (Valencia) — WooCommerce. Nombres tipo 'Artista – Título'."""
from .woocommerce import TiendaWoo


def separar(nombre):
    for sep in (" – ", " — ", " - "):
        if sep in nombre:
            artista, titulo = nombre.split(sep, 1)
            return artista.strip(), titulo.strip()
    return "", nombre.strip()


tienda = TiendaWoo(
    nombre="Nueva Tienda",
    web="https://nuevatienda.com",
    categoria_cd=123,   # el id de la categoría de CD
    separar=separar,
    formato=lambda producto, nombre: "CD",
)
```

Cambia el nombre, la web (solo el dominio, sin `/categoria-producto/...`) y el número de la categoría. Después regístrala (ver arriba) y reinicia la web.

### Probar una tienda antes de reiniciar

Desde la carpeta `cdtracker`, con un disco que sepas que tienen:

```bash
python3 -c "from tiendas import nuevatienda; print(nuevatienda.tienda.buscar('The Cure', 'Disintegration'))"
```

Si sale una lista con precios (en céntimos: `1590` = 15,90 €), funciona. Si sale `[]`, no ha encontrado el disco: revisa el número de categoría y cómo separa artista y título. Si sale un error con `HTTP Error 403` o `404`, la tienda no deja usar su API o la dirección no es correcta.

### Cambiar el nombre de una tienda o quitarla

- **Quitarla sin borrar nada:** desmárcala en «Buscar en N de M tiendas», en la web.
- **Quitarla del todo:** bórrala de `TIENDAS`, `CIUDADES` y `WEBS` (y su línea en `from . import ...`, si tiene archivo propio). Sus precios guardados dejan de mostrarse.
- **Cambiarle el nombre:** cambia el nombre en su archivo, en `CIUDADES` y en `WEBS`, y añade el cambio a `TIENDAS_RENOMBRADAS` en `db.py` (`{"Nombre viejo": "Nombre nuevo"}`) para que conserve los precios guardados.

### Otras tiendas (PrestaShop, Shopify, Odoo, webs propias)

Cada una ha necesitado código hecho a medida, según lo que deja hacer su web. Como punto de partida, estos son los archivos parecidos:

| La web es... | Cómo reconocerla | Archivo de ejemplo |
|---|---|---|
| Shopify | `https://LA-TIENDA/search/suggest.json?q=cure` devuelve datos | `tiendas/nakasha.py` |
| PrestaShop 1.7 | direcciones tipo `/es/123-cd`, botón «Añadir al carrito» | `tiendas/liquidator.py`, `tiendas/discmedi.py` |
| PrestaShop 1.6 | buscador en `/buscar?controller=search` | `tiendas/dondisco.py` |
| Odoo | direcciones tipo `/shop/category/...` | `tiendas/lametralleta.py` |
| Web propia | ninguna de las anteriores | `tiendas/marcapasos.py` |

Una forma de hacerlo sin saber programar: pega el archivo de ejemplo en un chat de Claude junto con la dirección de la tienda y una página de resultados de su buscador (o de su sección de CD), y pide que lo adapte. Pide también que respete el `robots.txt` de la tienda y deje 2 segundos entre peticiones (`PAUSA_SEGUNDOS`), como hacen las demás.
