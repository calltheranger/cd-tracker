# CD Tracker

CD Tracker te ayuda a encontrar CDs en **tiendas de discos independientes españolas**. Apuntas los discos que buscas y CD Tracker los busca por ti en unas 100 tiendas: tiendas con web propia (Revólver, Discmedi, Bloody Mary, Tremolo…) y tiendas que venden en Discogs (El Ártico, La Bomba, limboman…).

Para cada disco te muestra en qué tiendas está, qué edición es, cuánto cuesta y si les queda alguno. Cada vez que le das a **Actualizar**, vuelve a mirar todas las tiendas y pone al día los precios y el stock. Mientras busca, el botón pasa a decir **Parar**: si le das, corta la búsqueda y descarta lo que quede en cola; lo que ya se haya encontrado se queda guardado.

![CD Tracker: un disco con las tiendas que lo tienen, su edición y su precio, del más barato al más caro](docs/captura.png)

*Así se ve un disco en CD Tracker: arriba el precio más barato, y debajo las tiendas que lo tienen, con su edición y su precio. Las ediciones agotadas salen en gris.*

- **Es privado:** funciona solo en tu ordenador. No hay que crear ninguna cuenta y tus discos no se envían a ningún sitio (solo se consultan las webs de las tiendas), salvo que tú actives el mensaje diario por Telegram.
- **Es gratis** y no necesita instalar nada más que Python, un programa gratuito.
- **Es respetuoso con las tiendas:** las visita con calma (como mínimo 2 segundos entre visitas a cada tienda) y respeta lo que cada una permite.

---

## 1. Instalarlo (solo la primera vez)

### Paso 1: instala Python

CD Tracker está hecho con Python, así que tu ordenador necesita tenerlo.

- **Windows:** entra en https://www.python.org/downloads/ y pulsa el botón amarillo «Download Python». Abre el archivo descargado y, **antes de pulsar «Install Now», marca la casilla «Add python.exe to PATH»**, abajo del todo.
- **Mac:** entra en https://www.python.org/downloads/, descarga Python e instálalo como cualquier otro programa.
- **Linux:** normalmente ya viene instalado.

### Paso 2: descarga CD Tracker

1. En la página de CD Tracker en GitHub, pulsa el botón verde **«Code»** y luego **«Download ZIP»**.
2. Descomprime el archivo descargado (doble clic, o clic derecho → «Extraer todo»).
3. Mueve la carpeta que sale a un sitio donde la encuentres fácilmente, por ejemplo a «Documentos». Ahí se guardarán también tus discos.

---

## 2. Abrir CD Tracker (cada vez que quieras usarlo)

CD Tracker se abre escribiendo una orden en la **terminal** (una ventana para escribir órdenes). No hace falta saber nada de ella: solo hay que copiar una línea.

**Windows**

1. Abre la carpeta de CD Tracker.
2. Haz clic en la barra de dirección de la ventana (arriba, donde pone la ruta de la carpeta), escribe `cmd` y pulsa Intro. Se abre una ventana negra.
3. Escribe esto y pulsa Intro:
   ```
   py cdtracker.py web
   ```

**Mac**

1. Abre la aplicación **Terminal** (está en Aplicaciones → Utilidades).
2. Escribe `cd` seguido de un espacio, arrastra la carpeta de CD Tracker a la ventana de Terminal y pulsa Intro.
3. Escribe esto y pulsa Intro:
   ```
   python3 cdtracker.py web
   ```

**Linux**

1. Haz clic derecho dentro de la carpeta de CD Tracker → «Abrir en una terminal».
2. Escribe `python3 cdtracker.py web` y pulsa Intro.

Saldrá el mensaje `Abre http://127.0.0.1:8765`. Ahora abre tu navegador (Chrome, Firefox, Safari…) y entra en esta dirección:

> **http://127.0.0.1:8765**

Puedes guardarla en marcadores para la próxima vez.

**Importante:** deja la ventana de la terminal abierta mientras uses CD Tracker (puedes minimizarla). Si la cierras, la web deja de funcionar. Para cerrarlo cuando termines, ve a la terminal y pulsa **Ctrl + C** (en Mac también Ctrl, no Cmd), o simplemente cierra la ventana. Tus discos no se pierden: se quedan guardados para la próxima vez.

---

## 3. Cómo se usa

### Añadir discos

**A mano.** Escribe el **artista** y el **título del disco** en la tarjeta de arriba y pulsa **Añadir**. CD Tracker lo busca enseguida en todas las tiendas; mientras tanto, el botón de arriba pone «Buscando…». Tarda unos minutos, porque visita las tiendas una a una y con calma.

**Buscar por artista (para seguir varios de golpe).** En la misma tarjeta, junto a «Añadir», está **Discografía**. Ábrela, escribe el artista y pulsa **Ver discografía**: CD Tracker consulta MusicBrainz y te enseña sus álbumes con portada y año (si hay varios artistas con ese nombre, antes te deja elegir). Con las casillas *EPs*, *Directos* y *Recopilatorios* y el botón **Aplicar** puedes ver también esos otros tipos. Marca los discos que quieras y pulsa **Seguir los marcados**: se añaden todos de golpe y se buscan en las tiendas. Los que ya sigues salen con «ya lo sigues». Si MusicBrainz no responde, prueba en un momento. Para volver a tu lista, pulsa «← Volver a mi lista».

Consejos:
- Escribe el título tal como aparece en la portada. Da igual usar mayúsculas o no, y también las tildes («Bodegón» o «Bodegon»).
- Solo se buscan CDs (no vinilos ni casetes).

### Actualizar precios

Pulsa **Actualizar** (arriba a la derecha) para volver a mirar todos tus discos en todas las tiendas. Puede tardar un buen rato si tienes muchos discos; mientras, puedes seguir usando la web e incluso añadir discos nuevos (se buscarán al terminar).

### Leer los resultados

Debajo de cada disco aparece una tabla con una línea por cada tienda que lo tiene:
- **Tienda:** dónde está.
- **Edición:** el nombre del disco en esa tienda. Detrás, en una etiqueta, solo lo que la distingue de un CD normal: 2xCD, promo, de segunda mano, en qué estado está… Al pasar el ratón por encima sale el formato completo y, a veces, el sello. Si queda sin stock, lleva la marca «agotado».
- **Precio:** los de Discogs no incluyen el envío.

Haz clic en el nombre de la edición para abrir la página del disco en la tienda y comprarlo allí. También puedes pulsar el **precio grande** de la cabecera del disco: lleva a la misma oferta (la más barata con stock). CD Tracker no vende nada: solo te dice dónde está. Y si pulsas la **portada**, abre en Discogs su **mercado**: si el álbum tiene «master» (la ficha que reúne todas sus ediciones), las copias en CD a la venta de todas ellas, ordenadas de más barato a más caro; si la edición no tiene master (pasa con muchas ediciones sueltas), las copias a la venta de esa edición. CD Tracker lo averigua por su cuenta (una consulta a la API, en segundo plano); hasta que la tenga, la portada lleva a la búsqueda del álbum en Discogs, que también sirve. Los discos apartados en **«Discos sin resultado»** llevan el mismo enlace en su nombre.

De cada disco se ven las cinco ofertas más baratas; **«Ver N más»** enseña el resto (y el navegador se acuerda de los discos que has dejado desplegados). En el móvil, cada oferta ocupa dos líneas: la tienda y el precio arriba, y la edición debajo.

Si una tienda tiene varios ejemplares del mismo disco, sale solo el más barato, con «×2», «×3»…

### Historial de precios

Haz clic en el **título de un disco** para abrir su página: cuánto cuesta ahora, **el precio más bajo que ha tenido** (dónde y cuándo), un gráfico con la evolución de su mejor precio y la lista de cambios. El historial empieza el día que añadiste el disco.

### Página del artista en Rate Your Music

Haz clic en el **nombre del artista** para abrir su página en Rate Your Music (RYM). CD Tracker averigua la dirección en MusicBrainz, en segundo plano, al poco de añadir el disco. Mientras no la tenga, o si MusicBrainz no la conoce, el enlace abre la búsqueda de ese artista en RYM.

### Botones de cada disco

- **↻** busca de nuevo solo ese disco.
- **✕** junto al disco: deja de seguirlo (lo borra de la lista; antes te pide confirmación).
- **✕** al final de una línea de tienda: **descarta esa edición** («no es el disco que busco»). Útil cuando sale otro disco con un título parecido. No vuelve a aparecer; si te equivocas, abajo del disco sale «Volver a mostrar».

### Ordenar y filtrar

- **Ordenar:** por artista, del más barato al más caro o al revés.
- **Filtrar mi lista por artista:** escribe un nombre para ver solo los discos que sigues de ese artista.
- **Mostrar / Ocultar agotados:** enseña u oculta las ediciones que ya no tienen stock.
- Haz clic en el **nombre de una tienda** (en la columna «Tienda») para ver solo los discos que tiene. También sirve la **cuenta** de cada tienda en el panel **Tiendas**: si pone «5/10», al pulsarla ves esos 5 discos. Encima de la lista sale qué tienda estás viendo y **«✕ Ver todas»** para volver. CD Tracker recuerda el filtro hasta que lo quitas.

### Tema claro, oscuro o retro

El primer botón de arriba cambia el aspecto: **claro** (☀), **oscuro** (☾) y **retro** (✿), al estilo de los años setenta. El dibujo es el del tema al que pasas al pulsarlo. Cada navegador recuerda el suyo; mientras no elijas, sigue al sistema. Desde el retro, un toque te devuelve al diseño normal. Las fuentes del retro ([Righteous](fuentes/righteous-OFL.txt) y [Nunito](fuentes/nunito-OFL.txt)) son libres, con licencia OFL, y van incluidas.

### Qué ha cambiado desde tu última visita

Encima de la lista sale una línea con lo que ha cambiado desde la última vez que abriste CD Tracker (o, la primera vez, desde el principio del día): **discos más baratos**, discos que **vuelven a tener stock**, discos que **se han agotado**, discos **más caros** y **ediciones nuevas** que han aparecido en las tiendas. Solo se ve cuando hay algo que contar. Al pulsar **«Ver la lista de cambios»** se despliega uno a uno, con enlaces que llevan a cada disco.

Si tienes CD Tracker siempre encendido (p. ej. en un NAS, con la actualización automática de la noche), al abrirlo por la mañana la línea te resume lo que ha cambiado mientras no mirabas.

### Mensaje diario por Telegram (opcional)

Si tienes la actualización automática activada (ver el apartado 7), CD Tracker puede mandarte **un mensaje al día por Telegram**, al acabar, con todos los cambios desde el mensaje anterior. Cada disco enlaza con la oferta en su tienda. De 23:00 a 9:00 llega sin sonido, y si no ha cambiado nada, lo dice.

Pulsa el botón del **avión de papel**, arriba a la derecha, y sigue los pasos:
1. En Telegram, escribe a **@BotFather**, mándale `/newbot` y sigue sus instrucciones para crear tu bot. Es gratis.
2. Pega el **token** que te da en un archivo llamado `telegram_token.txt`, junto a `cdtracker.db` (en el NAS, en la carpeta `datos`). Es personal: no lo compartas.
3. Recarga la página, abre tu bot con el enlace, pulsa **Iniciar** y, de vuelta en CD Tracker, **Conectar**.

Con **Enviar prueba** ves al momento cómo queda. Si un día no se puede enviar, sus cambios van en el mensaje del día siguiente. El contenido de los mensajes pasa por los servidores de Telegram.

### Elegir en qué tiendas buscar

Pulsa **«Buscar en 114 de 114 tiendas»** para ver la lista de tiendas, con su ciudad y un enlace **↗** a su web. Desmarca las que no te interesen y pulsa **Guardar**: dejarán de buscarse y de mostrarse. Si vuelves a marcar una, se busca en ella enseguida.

### Discos sin resultado

Si un disco no aparece en **ninguna** tienda, sale de la lista para no buscarlo una y otra vez. Lo encontrarás al final de la página, en **«Discos sin resultado»**. Desde ahí puedes:
- **Volver a añadir** un disco (o todos) para buscarlo otra vez más adelante.
- **Borrarlo** (✕) o **Borrar todos**.

Además, el **nombre del disco es un enlace**: lleva al mismo sitio que las portadas de la lista, al mercado de Discogs — el del álbum con sus copias en CD a la venta si tiene master, o el de su edición si no lo tiene; mientras CD Tracker no lo haya averiguado, a la búsqueda del álbum. Sin ofertas no hay precio que sea enlace, así que es la manera más directa de mirar si sigue a la venta por otra parte.

Para apartar un disco, la búsqueda tiene que terminar bien en todas las tiendas. Si alguna falla con él (su web no responde, devuelve un error…), el disco se queda en la lista con el aviso **«La búsqueda no se ha completado (falló …)»** y se volverá a buscar en la siguiente actualización: como no se llegó a mirar en todas, aún podría estar en la que falló.

### Exportar la lista (CSV)

El botón **«Exportar»** de la cabecera abre una página con dos archivos que se abren con Excel, LibreOffice o cualquier hoja de cálculo: **la lista de discos** (con su mejor precio ahora mismo y la tienda donde está) y **el historial de precios** guardado, con cada cambio de precio o de stock de cada oferta. Sirven para mirar o analizar los datos cómodamente fuera de CD Tracker; no sustituyen a la copia de seguridad de la carpeta `datos` (ver más abajo).

---

## 4. Tiendas de Discogs: el token (opcional)

Una parte de las tiendas vende a través de **Discogs**. Para buscar en ellas, Discogs pide una «clave» personal llamada **token**. Es gratis y se hace una sola vez. Sin token, CD Tracker funciona igual, pero sin esas tiendas.

1. Crea una cuenta gratuita en https://www.discogs.com (si no la tienes) e inicia sesión.
2. Entra en https://www.discogs.com/settings/developers y pulsa **«Generar nuevo token»**.
3. Copia el código que aparece (una ristra larga de letras y números).
4. En la carpeta de CD Tracker, crea un archivo de texto llamado **`discogs_token.txt`** y pega dentro solo el código. Guárdalo.
   - En Windows, usa el Bloc de notas. Ojo: si tu Windows oculta las extensiones, escribe el nombre como `discogs_token` (sin `.txt`) para que no acabe llamándose `discogs_token.txt.txt`.
   - En Mac, usa TextEdit y elige Formato → «Convertir a texto normal» antes de guardar.
5. Cierra CD Tracker y vuelve a abrirlo.

**El token es personal: no lo compartas con nadie.** Quien lo tenga puede usar Discogs en tu nombre.

**Por qué buscar en Discogs tarda.** Discogs deja hacer 60 peticiones por minuto, y cada vendedor cuesta una por disco. Por eso CD Tracker guarda en su base de datos el inventario de CD de los vendedores pequeños (hasta 5.000 CD) y busca en esa copia sin pedir nada a Discogs. La copia se renueva cada noche, una hora antes de la actualización diaria, y también se descarga sola si falta (por ejemplo, la primera vez). Los vendedores grandes y los que ahora no tienen CD **no** se guardan: se les sigue preguntando en directo en cada búsqueda, por si han vuelto a tener alguno. Lo que aparece o desaparece en un vendedor guardado puede tardar hasta un día en verse.

---

## 5. Añadir muchos discos de golpe (opcional)

Si tienes una lista larga, en vez de añadirlos uno a uno puedes importarlos desde un archivo de texto:

1. Abre `discos.ejemplo.txt` (está en la carpeta) para ver el formato: un disco por línea, como `Artista - Título`.
2. Haz tu propia lista con el mismo formato y guárdala como `discos.txt` en la carpeta de CD Tracker.
3. Con CD Tracker cerrado, escribe en la terminal `py cdtracker.py importar discos.txt` (en Mac y Linux, `python3` en lugar de `py`).
4. Abre CD Tracker y pulsa **Actualizar**.

### Copias de seguridad

Cada noche, antes de renovar los inventarios y actualizar, CD Tracker guarda una copia de tus datos en la carpeta `copias`, junto a `cdtracker.db` (en el NAS, `datos/copias`), y conserva las **7 últimas**, una por día. Si un día no estaba encendido a esa hora, la hace al arrancar. Llevan tus discos, los precios con todo su historial y los ajustes. No llevan las portadas ni los inventarios de Discogs (se vuelven a descargar solos), ni tu `discogs_token.txt` o `telegram_token.txt`: guárdalos aparte.

**Para restaurar una copia:**
1. Para CD Tracker (en el NAS, detén el proyecto en la aplicación Docker).
2. Copia el archivo del día que quieras (por ejemplo `cdtracker-2027-01-02.db`) fuera de `copias`, junto a `cdtracker.db`. Cambia de nombre el `cdtracker.db` actual, por si acaso, y llama `cdtracker.db` a la copia. Si hay un `cdtracker.db-journal`, bórralo.
3. Vuelve a arrancarlo.

Las copias están en el mismo disco que los datos: sirven si algo se estropea o borras discos sin querer, pero no si falla el disco. Para eso, haz que la copia de seguridad del NAS incluya la carpeta `copias`, o guárdalas en otro disco o en un USB: en `compose.yaml`, quita el `#` de las dos líneas de las copias y pon la ruta de esa otra carpeta.

---

## 6. Preguntas frecuentes

**¿Dónde se guardan mis discos?**
En el archivo `cdtracker.db`, dentro de la carpeta de CD Tracker. CD Tracker hace cada día una **copia de seguridad** por su cuenta (ver [Copias de seguridad](#copias-de-seguridad)). Si un día descargas una versión nueva de CD Tracker, copia `cdtracker.db` (y `discogs_token.txt`, si lo tienes) a la carpeta nueva para conservar tus discos.

**La primera búsqueda tarda mucho. ¿Es normal?**
Sí. Hay unas 100 tiendas y CD Tracker las visita con calma para no molestarlas; algunas, como Vinylora o Tremolo, son especialmente lentas. Con unos pocos discos tarda unos minutos.

**Arriba pone que una tienda «encontraba 5 de tus discos y lleva 2 actualizaciones sin encontrar ninguno».**
Seguramente la tienda ha cambiado su web y CD Tracker ya no sabe leerla (si es un vendedor de Discogs, puede haber retirado sus artículos o estar de vacaciones). Abre su web con el enlace del aviso y busca uno de esos discos: si está, la tienda necesita un arreglo en CD Tracker. Mientras tanto sus discos salen como agotados, aunque puede que no lo estén. El aviso se quita solo cuando vuelve a encontrar algo, o con **«Entendido»**. Sale si tenía al menos 3 de tus discos, o si falla con todos en 3 actualizaciones seguidas.

**Arriba sale un aviso con el nombre de una tienda y un error.**
Esa tienda no respondió (puede estar caída o en mantenimiento). CD Tracker lo reintenta una vez y, si sigue fallando, lo avisa. Los demás resultados se guardan igual; prueba a actualizar más tarde. Puedes cerrar el mensaje con su ✕.

**Al abrirlo sale un error que dice «Address already in use» (en Windows, «Solo se permite un uso de cada dirección de socket»).**
CD Tracker ya está abierto en otra ventana de terminal. Usa esa, o ciérrala y vuelve a abrirlo.

**La terminal dice que no encuentra `py` o `python3`.**
Python no está instalado o, en Windows, no se marcó «Add python.exe to PATH» al instalarlo. Vuelve a instalarlo marcando esa casilla.

**¿Puedo usarlo desde el móvil?**
Si lo tienes en tu ordenador, no: la web solo se abre en ese ordenador. Si lo instalas en un NAS (apartado 7), sí, desde cualquier móvil conectado al wifi de casa.

**¿Se puede actualizar solo, cada día?**
Sí. Lo más sencillo es instalarlo en un NAS (ver el apartado 7), donde se actualiza solo a la hora que elijas. En tu ordenador (avanzado), programando la orden `python3 cdtracker.py actualizar` con el Programador de tareas de Windows o con `cron` en Mac y Linux. Por ejemplo, con cron, cada día a las 9:00:
```
0 9 * * * cd /ruta/a/cdtracker && python3 cdtracker.py actualizar >> actualizar.log 2>&1
```

---

## 7. Tenerlo siempre funcionando en un NAS (opcional)

Si tienes un NAS (un disco en red que está siempre encendido, como los de UGREEN, Synology o QNAP) que pueda usar **Docker**, puedes instalar CD Tracker en él. Así funciona día y noche, **se actualiza solo cada día** y lo abres desde el navegador de cualquier ordenador o móvil de tu casa, sin tener que arrancarlo.

Los pasos son para un **UGREEN NAS (UGOS Pro)**; en otras marcas son muy parecidos. Los nombres de los menús pueden variar un poco según la versión.

1. **Instala Docker en el NAS:** en el Centro de aplicaciones, busca «Docker» e instálalo.
2. **Crea una carpeta para CD Tracker:** con la aplicación Archivos del NAS, dentro de la carpeta compartida `docker` (o la que prefieras), crea una carpeta llamada `cdtracker`.
3. **Copia en ella `compose.yaml`:** es el único archivo que hace falta. [Ábrelo en GitHub](https://github.com/calltheranger/cd-tracker/blob/main/compose.yaml), pulsa el botón de descargar («Download raw file») y súbelo a `cdtracker` en el NAS. El programa en sí lo descarga Docker en el paso 5, ya preparado.
4. **Tus datos (opcional):**
   - Dentro de `cdtracker`, crea una carpeta llamada `datos`.
   - Si ya usabas CD Tracker en tu ordenador y quieres conservar tus discos, copia a `datos` tu archivo `cdtracker.db` (y la carpeta `portadas`, si quieres conservar las portadas).
   - Si tienes token de Discogs, copia a `datos` también tu `discogs_token.txt`.
   - **Importante:** en el NAS, CD Tracker solo mira dentro de `datos`. Si dejas `cdtracker.db` o `discogs_token.txt` en `cdtracker` (por ejemplo, porque copiaste tu carpeta entera), no los verá: empezará sin discos y sin las tiendas de Discogs.

   Tiene que quedar así:
   ```
   docker/cdtracker/
   ├── compose.yaml
   └── datos/
       ├── cdtracker.db
       └── discogs_token.txt
   ```
5. **Crea el proyecto en Docker:** abre la aplicación Docker → **Proyecto** → **Crear**. Ponle de nombre `cdtracker`, elige como ruta la carpeta `cdtracker` del paso 2 (usará su `compose.yaml`) y pulsa **Desplegar**. La primera vez tarda uno o dos minutos, mientras lo descarga.
6. **Ábrelo:** en el navegador de cualquier equipo de tu casa, entra en `http://IP-DEL-NAS:8765`, cambiando `IP-DEL-NAS` por la dirección de tu NAS (la ves en el Panel de control del NAS → Red, y suele ser algo como `192.168.1.50`). Guárdala en marcadores.

**Para comprobar que ha encontrado tus datos**, mira el **Registro** del contenedor (Docker → Contenedor → `cdtracker` → Registro). Al arrancar, CD Tracker escribe dónde están tus datos, cuántos discos tiene y si ha encontrado el token de Discogs:
```
Datos: /datos/cdtracker.db (32 discos)
Token de Discogs: encontrado en /datos/discogs_token.txt. Se usan las 87 tiendas de Discogs.
```
Si pone «sin discos» (y ya tenías una lista) o «Token de Discogs: NO encontrado», detén el proyecto, mueve esos archivos a la carpeta `datos` y vuelve a iniciarlo.

**Cosas que puedes cambiar** editando `compose.yaml` (y volviendo a desplegar el proyecto):
- `CDTRACKER_ACTUALIZAR_A: "00:00"`: la hora de la actualización diaria (por defecto, a medianoche; en formato de 24 horas, p. ej. `"09:00"` para las 9 de la mañana). Déjalo vacío (`""`) para que no se actualice solo.
- `"8765:8765"`: si el puerto 8765 ya lo usa otra cosa del NAS, cambia el **primer** número (por ejemplo `"8790:8765"`) y entra por ese puerto.

**Para actualizar CD Tracker** a la última versión no hay que copiar ni borrar nada: en la aplicación Docker, **Proyecto** → `cdtracker` → **⋯** → **Configuración** → **Configuración de Compose** → **Volver a desplegar**, marca **Descargar la última imagen** («Pull the latest image») y despliega. O, por SSH, desde la carpeta `cdtracker`:
```
sudo docker compose pull && sudo docker compose up -d
```
La primera línea del **Registro** tras arrancar dice qué versión es («Arranque de la versión v12»). Si una versión te da problemas, cambia en `compose.yaml` `:latest` por la anterior (por ejemplo `:v11`; [aquí están todas](https://github.com/calltheranger/cd-tracker/pkgs/container/cd-tracker)) y vuelve a desplegar.

Tus discos están en `datos`, así que no se pierden al actualizar. Dentro, en `copias`, está la copia de seguridad de cada día (ver [Copias de seguridad](#copias-de-seguridad)); conviene incluir esa carpeta en las copias del propio NAS, por si falla el disco. Para mirar o analizar los datos fuera del programa, también puedes descargarlos en CSV con el botón **«Exportar»** de la web, pero esa copia no sirve para restaurar el programa: la copia de seguridad completa es la carpeta `datos`.

> ⚠️ **No lo abras a internet.** CD Tracker no tiene contraseña: cualquiera que llegue a la dirección puede ver y cambiar tu lista. Dentro de tu casa no hay problema, pero no redirijas el puerto en el router ni lo publiques con el acceso remoto del NAS. Si quieres consultarlo fuera de casa, usa una VPN (por ejemplo, Tailscale, que tiene aplicación para NAS).

---

## 8. Tiendas incluidas

**Con web propia (21):** Revólver, EGE Botiga, Disco 100, BCore Disc, Jazz Msgrs., Discmedi y 8mm Records (Barcelona), Alta Fidelidad (Oviedo), La Metralleta, Nakasha, Four Skulls y Rotor Discos (Madrid), Discos Comix (Murcia), Marcapasos (Granada), Don Disco (Lugo), Tremolo (A Coruña), Vinylora (Vitoria), Supersonic (Santander), Bloody Mary (Irún), Música Autónoma (Donostia) y Underground (Cáceres).

**En Discogs (93, necesitan el token):** Ultra-Local, Wah Wah, La Conxita, Black Market, Lostracks, BCN City Recs, Crazy Great, 8mm (Discogs), BCore (Discogs), Better Times, Firadisc, elgatoandaluz, Unclugarrot, sanchonomicon, Bebsi, Vinil Vintage y El Acumulador (Barcelona), I Loviu Recs (León), Jesús Catalán (Oviedo), Espai Recs (Sabadell), HDS Colls. (Terrassa), Malpais Recs (Lanzarote), Piula Discos, Cristina Recs y Akasawa (Almería), Rosebud Recs y Tandori55 (Granada), Discos Babel (Pontevedra), Artabro, La Galleta, Poly Rock y La Musicalia (A Coruña), dentaku y La Gramola (Zaragoza), TotemTanz (Sevilla), Escridiscos, Elefant, Tapiman, Trivial Recs, David Balasch, Giradiscos, Hamelyn, Picolisto, Nano Cañas, RLazaro Discos, haole_redux, Ziggy Discos, mudo, jcprichart y Liquidator (Madrid), Devil Recs, Flexidiscos, Delta Recs y Rantamplin (Valencia), Fresno, Runaway Recs y Auntie Mo (Mallorca), CDLOKO y Munsterama (Vizcaya), 10000 Recs (Castelldefels), El Ártico (A Coruña), Carlos Prince, Recycle Rock, limboman, Erlantzgur, CI1982, shangrilaa, Asfalto, Estrobista, ngc891, RAB-751, arquimax, Planetes, davebuzzo, elmerkogan, Dubby_R, Jordi Maniac, Andergraun, Discobel, davizzz, plactron, floodzoog, Tinpop, La Malinche y O72 (España), Botxo Recs (Cerdanyola), La Bomba (Oviedo), Musicom (Girona), Sweet Grooves (Cáceres), Debonair79 (Burgos), Vinilmaniak (Vic), _rookie_ (Bilbao) y X4D Recs (Alicante).

---

# Parte técnica

Lo que sigue es para quien quiera entender cómo funciona por dentro o añadir tiendas. Para usar CD Tracker no hace falta.

## Órdenes

```bash
python3 cdtracker.py web                       # abre la web en http://127.0.0.1:8765
python3 cdtracker.py actualizar                # busca precios de todos los discos
python3 cdtracker.py anadir "Artista" "Título"  # añade un disco
python3 cdtracker.py importar discos.txt       # añade discos desde un archivo (ver discos.ejemplo.txt)
```

## Variables de entorno

Todas son opcionales; sin ellas, CD Tracker funciona como siempre en tu ordenador.

| Variable | Para qué | Por defecto |
|---|---|---|
| `CDTRACKER_HOST` | Desde dónde se puede abrir la web. `0.0.0.0` = desde toda la red | `127.0.0.1` (solo este equipo) |
| `CDTRACKER_PUERTO` | Puerto de la web | `8765` |
| `CDTRACKER_DATOS` | Carpeta de la base de datos, las portadas y `discogs_token.txt` | la carpeta del programa |
| `CDTRACKER_ACTUALIZAR_A` | Hora de la actualización automática diaria (`09:00`) | sin actualización automática |
| `CDTRACKER_COPIAS` | Carpeta de las copias de seguridad diarias | `copias`, junto a la base de datos |
| `CDTRACKER_INVENTARIOS_ANTES` | Minutos antes de la actualización diaria en que se renuevan los inventarios guardados de Discogs | `60` (sin hora de actualización: a las 23:00) |
| `DISCOGS_TOKEN` | Token de Discogs (en lugar del archivo) | — |

La imagen de Docker la construye GitHub (`.github/workflows/imagen.yml`) con cada push a `main`, solo si pasan las pruebas, y la publica en `ghcr.io/calltheranger/cd-tracker` como `latest` y `vN`. Para construirla tú, cambia `image:` por `build: .` en `compose.yaml` y usa `docker compose up -d --build`.

El `Dockerfile` ya pone `CDTRACKER_HOST=0.0.0.0` y `CDTRACKER_DATOS=/datos`; el `compose.yaml` monta `./datos` en `/datos` y fija la hora de actualización y la zona horaria. Con Docker en cualquier equipo: `docker compose up -d --build`.

## Cómo funciona

- Solo Python 3, sin dependencias. Por defecto la web escucha solo en `127.0.0.1` (no es accesible desde otros ordenadores; ver `CDTRACKER_HOST`).
- Los datos se guardan en `cdtracker.db` (SQLite) y las portadas en `portadas/`, en la carpeta del programa o en `CDTRACKER_DATOS`. La base de datos guarda un punto cada vez que cambia el precio o el stock de una edición (la web solo muestra el último).
- La línea «Cambios desde tu última visita» de la página principal no guarda nada en la base: compara el historial de precios con la fecha que cada navegador recuerda en una cookie (`visita`, que se pone al abrir la página). Si el navegador no la trae, se compara con el principio del día, y nunca más atrás de tres meses.
- Los iconos de la pestaña y los marcadores están en `iconos/`.
- Las tiendas desmarcadas en la web no se buscan (tampoco con `actualizar` desde la terminal) y sus resultados no se muestran.
- Un disco que, buscado en todas las tiendas sin que ninguna falle, no da ningún resultado pasa a «Discos sin resultado» y deja de buscarse. Los discos que tuvieron resultados y ahora están agotados siguen en la lista.
- Si una tienda falla con un disco, la búsqueda de ese disco no se da por terminada: no se aparta (podría estar en la tienda que falló) y en la web sale «La búsqueda no se ha completado (falló …): se volverá a buscar».
- Al arrancar la web, si hay tiendas nuevas (en las que aún no se han buscado tus discos), se buscan solas en segundo plano, solo en esas tiendas.
- Si una tienda falla, se reintenta una vez a los 5 s.
- Cada tienda se visita como mínimo con 2 s entre peticiones (Vinylora, 10 s, como pide su robots.txt). Se respeta el robots.txt de cada una.
- Vendedores de Discogs: se usa la API de Discogs con el token (en `discogs_token.txt` o en la variable de entorno `DISCOGS_TOKEN`). De los vendedores pequeños se descarga el inventario de CD entero y en los grandes se hace una búsqueda por disco, lo que suponga menos peticiones (Discogs permite 60 por minuto). Además, una vez por disco, una búsqueda en la API averigua el enlace al mercado: el «master» del álbum, o la propia edición si esta no tiene master (es el enlace que abre la portada y el nombre de los discos de «Discos sin resultado»).

## Cómo se busca en cada tienda

Cada tienda es un archivo en `tiendas/`:

- **WooCommerce** (API pública `/wp-json/wc/store/v1/products`, filtrando por la categoría de CD; ver `tiendas/woocommerce.py`): Revólver, EGE Botiga, Alta Fidelidad (CDs repartidos en subcategorías, también de segunda mano), Discos Comix (filtra por su atributo de formato; muestra el estado del disco y la funda), Tremolo (se descarga su categoría de CD entera, unos 550, porque su buscador solo encuentra la frase exacta), Vinylora (10 s entre peticiones; marca la segunda mano) y Four Skulls (toma el precio y el stock de la variante CD de los discos que se venden en CD y vinilo).
- **BCore:** WooCommerce, pero con el artista en las etiquetas, el formato en una clasificación propia y los CDs de discos con varios formatos como variantes.
- **Shopify** (buscador `/search/suggest.json`, una petición por disco): Nakasha y Supersonic.
- **PrestaShop:** Discmedi (su robots.txt prohíbe el buscador: se usa el filtro de artista de su catálogo) y Don Disco (artista y formato se sacan del nombre del producto).
- **Odoo:** La Metralleta (se abre la ficha de cada CD que coincide para saber el estado del ejemplar).
- **Webs propias:** Disco 100 (datos de cada página), Jazz Msgrs. (su robots.txt prohíbe el buscador: se lee su mapa del sitio y solo se abren las fichas de tus artistas), Marcapasos (tabla de resultados de su buscador), Bloody Mary (su buscador, por título y si no por artista; solo lista lo que está a la venta y no tiene página por disco), ROTOR (búsqueda avanzada; cada disco lista sus formatos con precio y stock) y 8mm Records (su buscador está desactivado: se lee su mapa del sitio, unas 37.000 fichas, y solo se abren las fichas CD de tus discos).
- **Discogs:** `tiendas/discogs.py`, una línea por vendedor. Los pequeños se buscan en una copia de su inventario guardada en la base de datos (`inventarios.py`); los grandes, disco a disco en directo.

## Cómo añadir una tienda tú mismo (requiere tocar el código)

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

Es lo más fácil. Hace falta el token de Discogs (ver «Tiendas de Discogs: el token»). Su dirección es del tipo `https://www.discogs.com/seller/NOMBRE/profile`.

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
| PrestaShop 1.7 | direcciones tipo `/es/123-cd`, botón «Añadir al carrito» | `tiendas/discmedi.py` |
| PrestaShop 1.6 | buscador en `/buscar?controller=search` | `tiendas/dondisco.py` |
| Odoo | direcciones tipo `/shop/category/...` | `tiendas/lametralleta.py` |
| Web propia | ninguna de las anteriores | `tiendas/marcapasos.py` |

Una forma de hacerlo sin saber programar: pega el archivo de ejemplo en un chat de Claude junto con la dirección de la tienda y una página de resultados de su buscador (o de su sección de CD), y pide que lo adapte. Pide también que respete el `robots.txt` de la tienda y deje 2 segundos entre peticiones (`PAUSA_SEGUNDOS`), como hacen las demás.
