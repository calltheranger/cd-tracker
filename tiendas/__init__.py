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
    "Revólver": "Barcelona", "EGE Botiga": "Barcelona", "Disco 100": "Barcelona",
    "BCore Disc": "Barcelona", "Jazz Msgrs.": "Barcelona", "Discmedi": "Barcelona",
    "Alta Fidelidad": "Oviedo", "La Metralleta": "Madrid", "Nakasha": "Madrid",
    "Discos Comix": "Murcia", "Marcapasos": "Granada", "Don Disco": "Lugo", "Tremolo": "A Coruña",
    "Vinylora": "Vitoria", "Four Skulls": "Madrid", "Supersonic": "Santander", "Bloody Mary": "Irún", "Rotor Discos": "Madrid", "8mm Records": "Barcelona", "Música Autónoma": "Donostia", "Ultra-Local": "Barcelona", "Espai Recs": "Sabadell",
    "Wah Wah": "Barcelona", "HDS Colls.": "Terrassa", "Malpais Recs": "Lanzarote",
    "Piula Discos": "Almería", "Escridiscos": "Madrid", "La Conxita": "Barcelona", "Devil Recs": "Valencia", "Fresno": "Mallorca", "10000 Recs": "Castelldefels", "El Ártico": "A Coruña", "Carlos Prince": "España", "Botxo Recs": "Cerdanyola", "Elefant": "Madrid", "La Bomba": "Oviedo", "Musicom": "Girona", "Black Market": "Barcelona", "Sweet Grooves": "Cáceres", "Recycle Rock": "España", "limboman": "España",
    "Lostracks": "Barcelona",
    "Flexidiscos": "Valencia",
    "Tapiman": "Madrid",
    "Trivial Recs": "Madrid",
    "BCN City Recs": "Barcelona",
    "Erlantzgur": "España",
    "Runaway Recs": "Mallorca",
    "CDLOKO": "Vizcaya",
    "Crazy Great": "Barcelona",
    "David Balasch": "Madrid",
    "8mm (Discogs)": "Barcelona",
    "BCore (Discogs)": "Barcelona",
    "Better Times": "Barcelona",
    "CI1982": "España",
    "Giradiscos": "Madrid",
    "Hamelyn": "Madrid",
    "Firadisc": "Barcelona",
    "Picolisto": "Madrid",
    "shangrilaa": "España",
    "Asfalto": "España",
    "Munsterama": "Vizcaya",
    "Rosebud Recs": "Granada",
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
    "Delta Recs": "Valencia",
    "Debonair79": "Burgos",
    "La Gramola": "Zaragoza",
    "Vinilmaniak": "Vic",
    "arquimax": "España",
    "haole_redux": "Madrid",
    "Planetes": "España",
    "Ziggy Discos": "Madrid",
    "La Galleta": "A Coruña",
    "Cristina Recs": "Almería",
    "Vinil Vintage": "Barcelona",
    "_rookie_": "Bilbao",
    "X4D Recs": "Alicante",
    "mudo": "Madrid",
    "jcprichart": "Madrid",
    "davebuzzo": "España",
    "elmerkogan": "España",
    "RLazaro Discos": "Madrid",
    "El Acumulador": "Barcelona", "I Loviu Recs": "León", "Poly Rock": "A Coruña",
    "Rantamplin": "Valencia", "Liquidator": "Madrid",
    "Dubby_R": "España", "Jordi Maniac": "España", "Andergraun": "España", "Discobel": "España", "davizzz": "España",
    "plactron": "España", "floodzoog": "España",
    "Underground": "Cáceres",
    "Jesús Catalán": "Oviedo",
    "Tinpop": "España", "La Malinche": "España", "O72": "España", "Akasawa": "Almería",
    "La Musicalia": "A Coruña", "Auntie Mo": "Mallorca",
}
# Web de cada tienda (sección de CD cuando la hay), enlazada en el mismo desplegable
_DISCOGS = "https://www.discogs.com/seller/{}/profile?format=CD"
WEBS = {
    "Revólver": "https://www.revolverrecords.es", "EGE Botiga": "https://egebotiga.com",
    "Disco 100": "https://www.disco100.com", "BCore Disc": "https://bcstore.bcoredisc.com",
    "Jazz Msgrs.": "https://www.jazzmessengers.com", "Discmedi": "https://www.discmedi.com/es/catalogo",
    "Alta Fidelidad": "https://discosaltafidelidad.es/seccion/cds/",
    "La Metralleta": "https://www.lametralleta.com/shop/category/cds-49",
    "Nakasha": "https://nakasha-spain.com/collections/discos-compactos",
    "Discos Comix": "https://discoscomix.com/categoria-producto/discos/",
    "Marcapasos": "https://www.discosmarcapasos.com/", "Don Disco": "https://dondisco.net/9-cd",
    "Tremolo": "https://tremolodiscos.com/categoria-producto/cd/",
    "Vinylora": "https://vinylora.com/categoria/cd/", "Four Skulls": "https://fourskulls.es/tienda/formato/cd/",
    "Supersonic": "https://discossupersonicsantander.com/collections/cd-1",
    "Bloody Mary": "https://www.bloodymary.biz/tienda/", "Rotor Discos": "https://www.rotordiscos.com/catalogo/",
    "8mm Records": "https://www.8mm-records.com/catalogue?filters=open",
    "Música Autónoma": "https://hcpunk.com/collections/cds",
    "Ultra-Local": _DISCOGS.format("ultralocal"), "Espai Recs": _DISCOGS.format("ESPAIRECORDS"),
    "Wah Wah": _DISCOGS.format("WahWahRecords"), "HDS Colls.": _DISCOGS.format("HDS-COLLECTORS"),
    "Malpais Recs": _DISCOGS.format("Malpais"), "Piula Discos": _DISCOGS.format("Piula"),
    "Escridiscos": _DISCOGS.format("Escridiscos"), "La Conxita": _DISCOGS.format("laconxitarecords"),
    "Devil Recs": _DISCOGS.format("DEVILRECORDS"), "Fresno": _DISCOGS.format("FRESNO-MALLORCA"),
    "10000 Recs": _DISCOGS.format("10000Records"), "El Ártico": _DISCOGS.format("ElArticoDiscos"),
    "Carlos Prince": _DISCOGS.format("CarlosPrince"), "Botxo Recs": _DISCOGS.format("Botxo"),
    "Elefant": _DISCOGS.format("ElefantRecords"), "La Bomba": _DISCOGS.format("labombarecords1"),
    "Musicom": _DISCOGS.format("musicom.es"), "Black Market": _DISCOGS.format("Black.Market.Records"),
    "Sweet Grooves": _DISCOGS.format("SweetGroovesrecords"), "Recycle Rock": _DISCOGS.format("RecycleRockShop"),
    "limboman": _DISCOGS.format("limboman"),
    "Lostracks": _DISCOGS.format("lostracks"),
    "Flexidiscos": _DISCOGS.format("flexidiscos"),
    "Tapiman": _DISCOGS.format("Tapiman"),
    "Trivial Recs": _DISCOGS.format("TrivialRecords"),
    "BCN City Recs": _DISCOGS.format("Barcelonacitycds"),
    "Erlantzgur": _DISCOGS.format("Erlantzgur"),
    "Runaway Recs": _DISCOGS.format("runawaydiscos"),
    "CDLOKO": _DISCOGS.format("CDLOKO"),
    "Crazy Great": _DISCOGS.format("CrazyGreatRecords"),
    "David Balasch": _DISCOGS.format("davidbalasch"),
    "8mm (Discogs)": _DISCOGS.format("BarcelonaReListen"),
    "BCore (Discogs)": _DISCOGS.format("BCORE-MAILORDER"),
    "Better Times": _DISCOGS.format("Bettertimes"),
    "CI1982": _DISCOGS.format("Collectorsitems1982"),
    "Giradiscos": _DISCOGS.format("acidmamma"),
    "Hamelyn": _DISCOGS.format("hamelyntech"),
    "Firadisc": _DISCOGS.format("FIRADISC"),
    "Picolisto": _DISCOGS.format("Picolisto1"),
    "shangrilaa": _DISCOGS.format("shangrilaa"),
    "Asfalto": _DISCOGS.format("Asfalto"),
    "Munsterama": _DISCOGS.format("MUNSTERAMA"),
    "Rosebud Recs": _DISCOGS.format("Rosebud-Records"),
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
    "Delta Recs": _DISCOGS.format("TurnOntheMusic"),
    "Debonair79": _DISCOGS.format("Debonair79"),
    "La Gramola": _DISCOGS.format("GRAMOLO"),
    "Vinilmaniak": _DISCOGS.format("Vinilmaniak"),
    "arquimax": _DISCOGS.format("arquimax"),
    "haole_redux": _DISCOGS.format("haole_redux"),
    "Planetes": _DISCOGS.format("Planetes"),
    "Ziggy Discos": _DISCOGS.format("ziggy_discos"),
    "La Galleta": _DISCOGS.format("GALLETAMUSICSHOP"),
    "Cristina Recs": _DISCOGS.format("CristinaRecords"),
    "Vinil Vintage": _DISCOGS.format("VINILVINTAGE"),
    "_rookie_": _DISCOGS.format("_rookie_"),
    "X4D Recs": _DISCOGS.format("X4D_Records"),
    "mudo": _DISCOGS.format("mudo"),
    "jcprichart": _DISCOGS.format("jcprichart"),
    "davebuzzo": _DISCOGS.format("davebuzzo"),
    "elmerkogan": _DISCOGS.format("elmerkogan"),
    "El Acumulador": _DISCOGS.format("el-acumulador"), "I Loviu Recs": _DISCOGS.format("ILOVIURECORDS.ES"),
    "Poly Rock": _DISCOGS.format("Polyrockers"), "Rantamplin": _DISCOGS.format("rantamplin"),
    "Liquidator": _DISCOGS.format("liquidatormusic"),
    "Dubby_R": _DISCOGS.format("Dubby_R"), "Jordi Maniac": _DISCOGS.format("Jordimaniac"),
    "Andergraun": _DISCOGS.format("Andergraun"), "Discobel": _DISCOGS.format("discobel"),
    "davizzz": _DISCOGS.format("davizzz"),
    "plactron": _DISCOGS.format("plactron"), "floodzoog": _DISCOGS.format("floodzoog"),
    "Underground": "https://undergroundrecordshop.es/comprar-discos-vinilo/?filter_formato=cd",
    "Jesús Catalán": _DISCOGS.format("jesuscatalan"),
    "Tinpop": _DISCOGS.format("TINPOP"), "La Malinche": _DISCOGS.format("josemy2"),
    "O72": _DISCOGS.format("O72"), "La Musicalia": _DISCOGS.format("lamusicalia"),
    "Auntie Mo": _DISCOGS.format("Auntie-Mo"), "Akasawa": _DISCOGS.format("akasawa"),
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


from . import altafidelidad, bcore, bloodymary, discmedi, discogs, discoscomix, disco100, dondisco, egebotiga, fourskulls, jazzmessengers, lametralleta, marcapasos, musica_autonoma, nakasha, ocho_mm, revolver, rotor, supersonic, tremolo, underground, vinylora  # noqa: E402

TIENDAS = [revolver.tienda, egebotiga.tienda, disco100.tienda, bcore.tienda, jazzmessengers.tienda, discmedi.tienda,
           altafidelidad.tienda, lametralleta.tienda,
           nakasha.tienda, discoscomix.tienda, marcapasos.tienda,
           dondisco.tienda, tremolo.tienda, vinylora.tienda,
           fourskulls.tienda, supersonic.tienda, bloodymary.tienda,
           rotor.tienda, ocho_mm.tienda, musica_autonoma.tienda, underground.tienda]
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
            discogs.mm8, discogs.bcstore,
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
            discogs.jcprichart, discogs.davebuzzo, discogs.elmerkogan,
            discogs.acumulador, discogs.iloviu, discogs.polyrock, discogs.rantamplin,
            discogs.liquidator, discogs.dubbyr, discogs.jordimaniac, discogs.andergraun,
            discogs.discobel, discogs.davizzz,
            discogs.plactron, discogs.floodzoog, discogs.jesuscatalan,
            discogs.tinpop, discogs.lamalinche, discogs.o72, discogs.lamusicalia,
            discogs.auntiemo, discogs.akasawa]
