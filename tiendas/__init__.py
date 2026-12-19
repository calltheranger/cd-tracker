"""Recolectores de tiendas y utilidades comunes para emparejar discos.

Cada tienda es un objeto con:
    NOMBRE = "Nombre visible"
    buscar(artista, titulo) -> list[dict]
Cada dict devuelto tiene: tienda, producto_id, nombre, url, precio (céntimos),
en_stock (bool), formato, sello.

Para añadir una tienda WooCommerce: copia egebotiga.py, cambia la web, la
categoría de CD y cómo se separa artista/título, y añádela a TIENDAS.
"""
import re
import unicodedata

# Ciudad de cada tienda (se muestra en el desplegable «Buscar en N de M tiendas»)
CIUDADES = {
    "Revólver Records": "Barcelona", "El Genio Equivocado": "Barcelona", "Disco 100": "Barcelona",
    "BCore Disc": "Barcelona", "Jazz Messengers": "Barcelona", "Discmedi Blau": "Barcelona",
    "Alta Fidelidad": "Oviedo", "La Metralleta": "Madrid", "Nakasha Discos": "Madrid",
    "Discos Comix": "Murcia", "Discos Marcapasos": "Granada", "Don Disco": "Lugo", "Tremolo Discos": "A Coruña",
    "Liquidator Music": "Madrid", "Vinylora": "Vitoria", "Four Skulls": "Madrid", "Supersonic Discos": "Santander", "Bloody Mary": "Irún", "ROTOR discos": "Madrid", "Ultra-Local Records": "Barcelona", "Espai Records": "Sabadell",
    "Wah Wah Records": "Barcelona", "HDS Collectors": "Terrassa", "Malpais Records": "Lanzarote",
    "Piula Discos": "Almería", "Escridiscos": "Madrid", "La Conxita": "Barcelona", "Devil Records": "Valencia", "Fresno": "Mallorca", "10000 Records": "Castelldefels", "El Ártico Discos": "A Coruña", "Carlos Prince": "España", "Botxo Records": "Cerdanyola", "Elefant Records": "Madrid", "La Bomba Records": "Oviedo", "MUSICOM": "Girona", "Black Market Records": "Barcelona", "Sweet Grooves Records": "Cáceres", "RecycleRockShop": "España", "limboman": "España",
    "Lostracks Records": "Barcelona",
    "Flexidiscos": "Valencia",
    "Tapiman": "Madrid",
    "Trivial Records": "Madrid",
    "Barcelona City Records": "Barcelona",
    "Erlantzgur": "España",
    "Runaway Records": "Mallorca",
    "CDLOKO": "Vizcaya",
    "Crazy Great Records": "Barcelona",
    "David Balasch": "Madrid",
    "8mm Records": "Barcelona",
    "hcpunk.com": "Donostia",
    "BCstore": "Barcelona",
    "Better Times Records": "Barcelona",
    "CollectorsItems1982": "España",
    "Giradiscos": "Madrid",
    "Hamelyn": "Madrid",
    "Firadisc": "Barcelona",
    "Picolisto": "Madrid",
    "shangrilaa": "España",
    "Asfalto": "España",
    "Munsterama": "Vizcaya",
    "Rosebud Records": "Granada",
    "Estrobista": "España",
    "elgatoandaluz": "Barcelona",
    "Unclugarrot": "Barcelona",
    "sanchonomicon": "Barcelona",
    "Discos Babel": "Pontevedra",
    "Nano Cañas": "Madrid",
    "Artabro": "A Coruña",
    "Bebsi": "Barcelona",
    "dentaku": "Zaragoza",
    "TotemTanz": "Sevilla",
    "ngc891": "España",
    "RAB-751": "España",
    "Tandori55": "Granada",
    "Delta Records": "Valencia",
    "Debonair79": "Burgos",
    "La Gramola": "Zaragoza",
    "Vinilmaniak": "Vic",
    "arquimax": "España",
    "haole_redux": "Madrid",
    "Planetes": "España",
    "Ziggy Discos": "Madrid",
    "La Galleta": "A Coruña",
    "Cristina Records": "Almería",
    "Vinil Vintage": "Barcelona",
    "_rookie_": "Bilbao",
    "X4D Records": "Alicante",
    "mudo": "Madrid",
    "jcprichart": "Madrid",
    "davebuzzo": "España",
    "elmerkogan": "España",
    "RLazaro Discos": "Madrid",
}
# Web de cada tienda (sección de CD cuando la hay), enlazada en el mismo desplegable
_DISCOGS = "https://www.discogs.com/seller/{}/profile?format=CD"
WEBS = {
    "Revólver Records": "https://www.revolverrecords.es", "El Genio Equivocado": "https://egebotiga.com",
    "Disco 100": "https://www.disco100.com", "BCore Disc": "https://bcstore.bcoredisc.com",
    "Jazz Messengers": "https://www.jazzmessengers.com", "Discmedi Blau": "https://www.discmedi.com/es/catalogo",
    "Alta Fidelidad": "https://discosaltafidelidad.es/seccion/cds/",
    "La Metralleta": "https://www.lametralleta.com/shop/category/cds-49",
    "Nakasha Discos": "https://nakasha-spain.com/collections/discos-compactos",
    "Discos Comix": "https://discoscomix.com/categoria-producto/discos/",
    "Discos Marcapasos": "https://www.discosmarcapasos.com/", "Don Disco": "https://dondisco.net/9-cd",
    "Tremolo Discos": "https://tremolodiscos.com/categoria-producto/cd/",
    "Liquidator Music": "https://www.liquidatormusic.com/tienda/es/520-musica",
    "Vinylora": "https://vinylora.com/categoria/cd/", "Four Skulls": "https://fourskulls.es/tienda/formato/cd/",
    "Supersonic Discos": "https://discossupersonicsantander.com/collections/cd-1",
    "Bloody Mary": "https://www.bloodymary.biz/tienda/", "ROTOR discos": "https://www.rotordiscos.com/catalogo/",
    "Ultra-Local Records": _DISCOGS.format("ultralocal"), "Espai Records": _DISCOGS.format("ESPAIRECORDS"),
    "Wah Wah Records": _DISCOGS.format("WahWahRecords"), "HDS Collectors": _DISCOGS.format("HDS-COLLECTORS"),
    "Malpais Records": _DISCOGS.format("Malpais"), "Piula Discos": _DISCOGS.format("Piula"),
    "Escridiscos": _DISCOGS.format("Escridiscos"), "La Conxita": _DISCOGS.format("laconxitarecords"),
    "Devil Records": _DISCOGS.format("DEVILRECORDS"), "Fresno": _DISCOGS.format("FRESNO-MALLORCA"),
    "10000 Records": _DISCOGS.format("10000Records"), "El Ártico Discos": _DISCOGS.format("ElArticoDiscos"),
    "Carlos Prince": _DISCOGS.format("CarlosPrince"), "Botxo Records": _DISCOGS.format("Botxo"),
    "Elefant Records": _DISCOGS.format("ElefantRecords"), "La Bomba Records": _DISCOGS.format("labombarecords1"),
    "MUSICOM": _DISCOGS.format("musicom.es"), "Black Market Records": _DISCOGS.format("Black.Market.Records"),
    "Sweet Grooves Records": _DISCOGS.format("SweetGroovesrecords"), "RecycleRockShop": _DISCOGS.format("RecycleRockShop"),
    "limboman": _DISCOGS.format("limboman"),
    "Lostracks Records": _DISCOGS.format("lostracks"),
    "Flexidiscos": _DISCOGS.format("flexidiscos"),
    "Tapiman": _DISCOGS.format("Tapiman"),
    "Trivial Records": _DISCOGS.format("TrivialRecords"),
    "Barcelona City Records": _DISCOGS.format("Barcelonacitycds"),
    "Erlantzgur": _DISCOGS.format("Erlantzgur"),
    "Runaway Records": _DISCOGS.format("runawaydiscos"),
    "CDLOKO": _DISCOGS.format("CDLOKO"),
    "Crazy Great Records": _DISCOGS.format("CrazyGreatRecords"),
    "David Balasch": _DISCOGS.format("davidbalasch"),
    "8mm Records": _DISCOGS.format("BarcelonaReListen"),
    "hcpunk.com": _DISCOGS.format("ABODS"),
    "BCstore": _DISCOGS.format("BCORE-MAILORDER"),
    "Better Times Records": _DISCOGS.format("Bettertimes"),
    "CollectorsItems1982": _DISCOGS.format("Collectorsitems1982"),
    "Giradiscos": _DISCOGS.format("acidmamma"),
    "Hamelyn": _DISCOGS.format("hamelyntech"),
    "Firadisc": _DISCOGS.format("FIRADISC"),
    "Picolisto": _DISCOGS.format("Picolisto1"),
    "shangrilaa": _DISCOGS.format("shangrilaa"),
    "Asfalto": _DISCOGS.format("Asfalto"),
    "Munsterama": _DISCOGS.format("MUNSTERAMA"),
    "Rosebud Records": _DISCOGS.format("Rosebud-Records"),
    "Estrobista": _DISCOGS.format("Estrobista"),
    "elgatoandaluz": _DISCOGS.format("elgatoandaluz"),
    "Unclugarrot": _DISCOGS.format("Unclugarrot"),
    "sanchonomicon": _DISCOGS.format("sanchonomicon"),
    "Discos Babel": _DISCOGS.format("Discosbabel-oeste"),
    "Nano Cañas": _DISCOGS.format("nanocanas"),
    "Artabro": _DISCOGS.format("Artabro"),
    "Bebsi": _DISCOGS.format("Bebsi"),
    "dentaku": _DISCOGS.format("dentaku"),
    "TotemTanz": _DISCOGS.format("TotemTanz"),
    "ngc891": _DISCOGS.format("ngc891"),
    "RLazaro Discos": _DISCOGS.format("RLazaroDiscos"),
    "RAB-751": _DISCOGS.format("RAB-751"),
    "Tandori55": _DISCOGS.format("Tandori55"),
    "Delta Records": _DISCOGS.format("TurnOntheMusic"),
    "Debonair79": _DISCOGS.format("Debonair79"),
    "La Gramola": _DISCOGS.format("GRAMOLO"),
    "Vinilmaniak": _DISCOGS.format("Vinilmaniak"),
    "arquimax": _DISCOGS.format("arquimax"),
    "haole_redux": _DISCOGS.format("haole_redux"),
    "Planetes": _DISCOGS.format("Planetes"),
    "Ziggy Discos": _DISCOGS.format("ziggy_discos"),
    "La Galleta": _DISCOGS.format("GALLETAMUSICSHOP"),
    "Cristina Records": _DISCOGS.format("CristinaRecords"),
    "Vinil Vintage": _DISCOGS.format("VINILVINTAGE"),
    "_rookie_": _DISCOGS.format("_rookie_"),
    "X4D Records": _DISCOGS.format("X4D_Records"),
    "mudo": _DISCOGS.format("mudo"),
    "jcprichart": _DISCOGS.format("jcprichart"),
    "davebuzzo": _DISCOGS.format("davebuzzo"),
    "elmerkogan": _DISCOGS.format("elmerkogan"),
}
USER_AGENT = "cdtracker/0.1 (seguimiento personal de precios; uso privado)"
PAUSA_SEGUNDOS = 2.0  # entre peticiones a la misma tienda


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.lower().replace("&", " and ")
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return " ".join(texto.split())


def _sin_the(s):
    return s[4:] if s.startswith("the ") else s


def mismo_artista(a, b):
    """Iguales (sin 'The' delante), o uno contiene entero al otro y el más corto
    tiene al menos dos palabras: 'Jimi Hendrix' = 'Jimi Hendrix Experience'.
    Con una sola palabra no ('Cola' no es 'Coca Cola')."""
    a, b = _sin_the(normalizar(a)), _sin_the(normalizar(b))
    if a == b:
        return True
    corto, largo = sorted((a, b), key=len)
    return len(corto.split()) >= 2 and f" {corto} " in f" {largo} "


def _una_letra_de_diferencia(a, b):
    """True si se pasa de a a b cambiando, quitando o poniendo una sola letra."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


def coincide(artista_buscado, titulo_buscado, artista_prod, titulo_prod):
    """El artista debe coincidir y el título del producto debe contener
    todas las palabras del título buscado (así se incluyen ediciones
    deluxe, remasters, etc.).

    Se tolera UNA errata en el título: una palabra de 4 letras o más que
    solo cambie en una letra ('You Made Me' / 'You Make Me'). Solo si el
    título tiene 3 palabras o más: en títulos cortos una letra puede ser
    otro disco ('Blur' / 'Blue')."""
    if not mismo_artista(artista_buscado, artista_prod):
        return False
    palabras = set(normalizar(titulo_prod).split())
    buscadas = normalizar(titulo_buscado).split()
    tolerar = len(buscadas) >= 3
    erratas = 0
    for p in buscadas:
        if p in palabras:
            continue
        if tolerar and len(p) >= 4 and any(len(q) >= 4 and _una_letra_de_diferencia(p, q) for q in palabras):
            erratas += 1
            if erratas <= 1:
                continue
        return False
    return True


from . import altafidelidad, bcore, bloodymary, discmedi, discogs, discoscomix, disco100, dondisco, egebotiga, fourskulls, jazzmessengers, lametralleta, liquidator, marcapasos, nakasha, revolver, rotor, supersonic, tremolo, vinylora  # noqa: E402

TIENDAS = [revolver.tienda, egebotiga.tienda, disco100.tienda, bcore.tienda, jazzmessengers.tienda, discmedi.tienda,
           altafidelidad.tienda, lametralleta.tienda,
           nakasha.tienda, discoscomix.tienda, marcapasos.tienda,
           dondisco.tienda, tremolo.tienda, liquidator.tienda, vinylora.tienda,
           fourskulls.tienda, supersonic.tienda, bloodymary.tienda,
           rotor.tienda]
# Los vendedores de Discogs necesitan un token personal (ver tiendas/discogs.py);
# sin él no se usan, para no llenar cada actualización de errores.
if discogs.hay_token():
    TIENDAS += [discogs.ultralocal, discogs.espai, discogs.wahwah, discogs.hds, discogs.malpais, discogs.piula,
                discogs.escridiscos, discogs.conxita, discogs.devil, discogs.fresno,
                discogs.diezmil, discogs.artico, discogs.carlosprince,
                discogs.botxo, discogs.elefant, discogs.labomba,
                discogs.musicom, discogs.blackmarket, discogs.sweetgrooves,
                discogs.recyclerock, discogs.limboman, discogs.lostracks, discogs.flexidiscos,
                discogs.tapiman, discogs.trivial, discogs.bcncity, discogs.erlantzgur,
                discogs.runaway, discogs.cdloko, discogs.crazygreat, discogs.balasch,
            discogs.mm8, discogs.abods, discogs.bcstore,
            discogs.bettertimes, discogs.collectors82, discogs.giradiscos,
            discogs.hamelyn, discogs.firadisc, discogs.picolisto, discogs.shangrilaa,
            discogs.asfalto, discogs.munsterama, discogs.rosebud, discogs.estrobista,
            discogs.elgatoandaluz, discogs.unclugarrot, discogs.sanchonomicon,
            discogs.babel, discogs.nanocanas,
            discogs.artabro, discogs.bebsi, discogs.dentaku, discogs.totemtanz,
            discogs.ngc891, discogs.rlazaro,
            discogs.rab751, discogs.tandori55, discogs.delta, discogs.debonair79,
            discogs.gramola, discogs.vinilmaniak, discogs.arquimax, discogs.haole,
            discogs.planetes, discogs.ziggy, discogs.galleta, discogs.cristina,
            discogs.vinilvintage, discogs.rookie, discogs.x4d, discogs.mudo,
            discogs.jcprichart, discogs.davebuzzo, discogs.elmerkogan]
