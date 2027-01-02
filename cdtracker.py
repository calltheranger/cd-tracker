#!/usr/bin/env python3
"""cdtracker — sigue precios de una lista de CDs en tiendas españolas.

Uso:
    python3 cdtracker.py web                      # abre la web en http://127.0.0.1:8765
    python3 cdtracker.py actualizar               # busca precios de todos los discos
    python3 cdtracker.py anadir "Artista" "Título" [precio_objetivo]
    python3 cdtracker.py importar discos.txt      # una línea por disco: Artista - Título [; precio]
"""
import json
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import db
import portadas
import salud
from tiendas import TIENDAS


# Un candado por tienda: nunca dos peticiones a la vez a la misma tienda,
# aunque se busque en varias tiendas en paralelo.
_candados = {id(t): threading.Lock() for t in TIENDAS}


REINTENTO_SEGUNDOS = 5


MAX_HILOS = 32   # búsquedas a la vez: con una por tienda y disco (cientos), se agotaban los ficheros abiertos
PORTADA_PRIMERO_HASTA = 5   # con tantos discos o menos, la portada se busca antes que los precios


def _buscar_en(tienda, d, tiempos=None, copias=None):
    # Si falla (la tienda tarda demasiado, devuelve una página de error...), se
    # reintenta una vez al cabo de unos segundos: suelen ser fallos puntuales.
    # Si vuelve a fallar, el error llega a la web.
    # tiempos: si se da, apunta cuándo empezó y acabó la tienda (ver resumen_tiempos).
    # copias: si se da, apunta las tiendas que han buscado en una copia guardada (Discogs).
    with _candados[id(tienda)]:
        inicio = time.monotonic()
        try:
            try:
                resultado = tienda.buscar(d["artista"], d["titulo"])
            except Exception:
                time.sleep(REINTENTO_SEGUNDOS)
                resultado = tienda.buscar(d["artista"], d["titulo"])
            if copias is not None and getattr(tienda, "desde_copia", False):
                copias.add(tienda.NOMBRE)
            return resultado
        finally:
            if tiempos is not None:
                tiempos.setdefault(tienda.NOMBRE, []).append((inicio, time.monotonic()))


def duracion_txt(segundos):
    """8.24 -> '8,2 s'; 31 -> '31 s'; 91 -> '1 min 31 s'."""
    if segundos < 10:
        return f"{segundos:.1f}".replace(".", ",") + " s"
    s = round(segundos)
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def resumen_tiempos(tiendas, tiempos, total, n_webs=5, copias=()):
    """Cuánto ha tardado la búsqueda y qué tiendas han sido las más lentas.
    Los vendedores de Discogs comparten un límite de 60 peticiones por minuto, así
    que se cuentan juntos; las webs propias van a la vez y se ordenan por lo que tardan."""
    discogs = [t.NOMBRE for t in tiendas if hasattr(t, "preparar") and t.NOMBRE in tiempos]
    webs = sorted(((sum(fin - ini for ini, fin in tiempos[t.NOMBRE]), t.NOMBRE) for t in tiendas
                   if not hasattr(t, "preparar") and t.NOMBRE in tiempos), reverse=True)
    partes = [f"Búsqueda de {duracion_txt(total)}."]
    if discogs:
        intervalos = [i for n in discogs for i in tiempos[n]]
        en_copia = sum(n in copias for n in discogs)
        partes.append(f"Discogs ({len(discogs)} vendedores - {en_copia} cached): "
                      f"{duracion_txt(max(f for _, f in intervalos) - min(i for i, _ in intervalos))}"
                      " (el límite es de 60 peticiones por minuto).")
    if webs:
        partes.append("Webs más lentas: " + ", ".join(f"{n} {duracion_txt(s)}" for s, n in webs[:n_webs]) + ".")
    return " ".join(partes)


def actualizar(con, solo_disco=None, log=print, progreso=None, tiendas=None, apartados=None, resumen=None, parar=None):
    """Busca precios (y portada si falta) de todos los discos o de uno, en todas
    las tiendas o solo en las indicadas (p. ej. las recién añadidas). Las tiendas
    apagadas en la web se saltan siempre.

    Los discos apartados por no tener resultados no se buscan (salvo pidiendo
    ese disco). Un disco que, buscado en todas las tiendas sin ningún fallo, no
    tiene ningún resultado se aparta; su nombre se añade a la lista apartados.
    Si con un disco falla alguna tienda, su búsqueda no se puede dar por terminada:
    no se aparta (podría estar en la que falló) y se le guarda una nota con las
    tiendas fallidas, para que la web no lo presente como «no encontrado».
    progreso(hechos, total, actual, tienda=None) se llama al empezar cada disco y al acabar; con un solo
    disco, además, antes de cada tienda (hechos y total cuentan tiendas, y tienda dice cuál se espera).
    resumen(texto) se llama al acabar con lo que ha tardado la búsqueda y las tiendas más lentas.
    parar: función sin argumentos; mientras devuelva True se deja de buscar (se cancela
    lo que quede pendiente) y no se apartan discos ni se marcan tiendas como buscadas."""
    apagadas = db.tiendas_apagadas(con)
    completa = tiendas is None   # en todas las tiendas: solo así se puede decir que no hay nada
    tiendas = [t for t in (tiendas or TIENDAS) if t.NOMBRE not in apagadas]
    if not tiendas:
        return []
    # solo_disco: el id de un disco, o una tupla de ids (p. ej. los que se vuelven a añadir)
    ids = tuple(solo_disco) if isinstance(solo_disco, (tuple, list)) else (solo_disco,) if solo_disco else ()
    q = "SELECT * FROM discos" + (f" WHERE id IN ({','.join('?' * len(ids))})" if ids
                                  else " WHERE sin_resultados IS NULL") + " ORDER BY artista, titulo"
    discos = con.execute(q, ids).fetchall()
    errores = []
    parada = False
    tiempos, copias, inicio = {}, set(), time.monotonic()
    for t in tiendas:  # las de Discogs eligen cómo buscar según cuántos discos son
        if hasattr(t, "preparar"):
            t.preparar(len(discos))
    # Todas las búsquedas (disco × tienda) se encolan de golpe: las tiendas trabajan
    # a la vez y, mientras aquí se guarda un disco, ya se está buscando el siguiente.
    with ThreadPoolExecutor(max_workers=min(MAX_HILOS, 2 * len(tiendas))) as pool:
        pendientes = [[(t, pool.submit(_buscar_en, t, d, tiempos, copias)) for t in tiendas] for d in discos]
        try:
            if len(discos) <= PORTADA_PRIMERO_HASTA:
                # Las tiendas ya están buscando: mientras tanto, la portada y el año (MusicBrainz),
                # que llegan en pocos segundos; el disco nuevo se ve con su portada antes que con los precios.
                for d in discos:
                    for aviso in (portadas.actualizar_portada(con, d, previa=True), portadas.actualizar_anio(con, d)):
                        if aviso:
                            log(f"  AVISO {aviso}")
            for n, (d, busquedas) in enumerate(zip(discos, pendientes)):
                if parar and parar():   # parado: lo que queda de este y de los demás se cancela abajo
                    parada = True
                    break
                if progreso:
                    progreso(n, len(discos), f"{d['artista']} – {d['titulo']}")
                fallos = len(errores)
                avance = None
                if progreso and len(discos) == 1:   # un solo disco: la barra avanza tienda a tienda
                    avance = lambda i, tienda, d=d: progreso(i, len(tiendas), f"{d['artista']} – {d['titulo']}", tienda)
                parada_disco = _guardar_disco(con, d, busquedas, errores, log, avance, parar)
                if not parada_disco:
                    if errores[fallos:]:
                        # Han fallado tiendas con este disco: la búsqueda no se pudo
                        # terminar, así que no se puede dar por no encontrado (podría
                        # estar en la que falló). Se deja la nota para la web y no se
                        # aparta: se volverá a buscar en la siguiente actualización.
                        db.marcar_busqueda_incompleta(con, d["id"], [e.tienda for e in errores[fallos:]])
                    elif completa:
                        # Búsqueda entera sin fallos: quita la nota de una búsqueda
                        # anterior (si la hay) y, si no hay nada, aparta el disco.
                        db.limpiar_busqueda_incompleta(con, d["id"])
                        if db.existe_disco(con, d["id"]) and not db.n_resultados(con, d["id"]):
                            db.apartar_sin_resultados(con, d["id"])
                            log(f"  Sin resultados: {d['artista']} – {d['titulo']} (apartado)")
                            if apartados is not None:
                                apartados.append(f"{d['artista']} – {d['titulo']}")
        finally:
            for busquedas in pendientes:  # si algo falla, no seguir buscando
                for _, f in busquedas:
                    f.cancel()
    if progreso:
        progreso(len(discos), len(discos), None)
    if resumen and tiempos:
        resumen(resumen_tiempos(tiendas, tiempos, time.monotonic() - inicio, copias=copias))
    if not solo_disco and discos and not parada:
        # Una tienda cuenta como buscada si ha respondido al menos para un disco
        # (si ha fallado en todos, se volverá a intentar al arrancar la web).
        # Si se paró a mitad, no: al arrancar la web se terminarán de buscar las que falten.
        fallos = {t.NOMBRE: sum(e.startswith(f"{t.NOMBRE} / ") for e in errores) for t in tiendas}
        db.marcar_tiendas_buscadas(con, [n for n, f in fallos.items() if f < len(discos)])
        if completa:   # ¿alguna que daba resultados ha dejado de darlos?
            resultados = {t.NOMBRE: {} for t in tiendas}
            for d, busquedas in zip(discos, pendientes):
                for t, f in busquedas:
                    resultados[t.NOMBRE][d["id"]] = None if f.exception() else len(f.result())
            for tienda in salud.anotar(con, resultados):
                log(f"  AVISO {tienda} daba resultados y ha dejado de darlos: puede que haya cambiado su web")
    return errores


def tiendas_sin_buscar(con):
    """Tiendas recién añadidas: aún no se han buscado tus discos en ellas."""
    hechas = db.tiendas_buscadas(con) | db.tiendas_apagadas(con)
    return [t for t in TIENDAS if t.NOMBRE not in hechas]


class ErrorTienda(str):
    """Un fallo de una tienda con un disco. Es un texto ('Tienda / Artista – Título: causa'),
    pero guarda también sus partes para poder agrupar los fallos por tienda."""

    def __new__(cls, tienda, disco, causa):
        e = super().__new__(cls, f"{tienda} / {disco}: {causa}")
        e.tienda, e.disco, e.causa = tienda, disco, causa
        return e


def causa_legible(e):
    """Explica en palabras sencillas los fallos más habituales de conexión y las
    respuestas que llegan sin los datos que se esperaban."""
    texto = str(e)
    codigo = getattr(e, "code", None)
    if isinstance(e, json.JSONDecodeError):
        # La tienda ha respondido, pero sin el JSON que se esperaba: una página
        # HTML de error, una respuesta vacía... (BCore Disc lo hace de vez en
        # cuando). El mensaje crudo («Expecting value: line 1 column 1») no dice
        # nada de qué pasa; el detalle queda en el registro, entre corchetes.
        cuerpo = (getattr(e, "doc", "") or "").lstrip()
        if not cuerpo:
            causa = "su web no ha devuelto nada"
        elif cuerpo.startswith("<"):
            causa = "su web ha devuelto una página de error en lugar de los datos"
        else:
            causa = "su web ha devuelto datos que no se pueden leer"
        return causa + " (suele ser un fallo temporal; se volverá a buscar)"
    if "CERTIFICATE_VERIFY_FAILED" in texto:
        if "expired" in texto:
            return ("su web tiene el certificado de seguridad caducado "
                    "(es cosa de la tienda: se arreglará cuando lo renueve)")
        return "su web tiene un certificado de seguridad no válido"
    if isinstance(codigo, int):
        if codigo == 429:
            return "su web pide que se le hagan menos peticiones (HTTP 429)"
        if codigo == 403:
            return "su web ha rechazado la conexión (HTTP 403)"
        if codigo == 404:
            return "no se encuentra la página en su web (HTTP 404)"
        if codigo >= 500:
            return f"su web está dando errores (HTTP {codigo})"
    if "timed out" in texto or isinstance(e, TimeoutError):
        return "su web no ha respondido a tiempo"
    if "Name or service not known" in texto or "getaddrinfo" in texto or "nodename nor servname" in texto:
        return "no se encuentra su web (¿falla la conexión a internet?)"
    if isinstance(e, (ConnectionResetError, ConnectionRefusedError)) or "Connection reset" in texto \
            or "Connection refused" in texto:
        return "su web ha cortado la conexión"
    return texto


def agrupar_errores(errores):
    """Un aviso por tienda en lugar de uno por disco: si una tienda falla con
    muchos discos (p. ej. porque su web está caída), sale una sola línea."""
    por_tienda, salida = {}, []
    for e in errores:
        if isinstance(e, ErrorTienda):
            if e.tienda not in por_tienda:
                por_tienda[e.tienda] = []
                salida.append(e.tienda)   # sitio de la tienda en la lista
            por_tienda[e.tienda].append(e)
        else:
            salida.append(None)
            por_tienda[id(e)] = e
    lineas, otros = [], iter(e for e in errores if not isinstance(e, ErrorTienda))
    for x in salida:
        if x is None:
            lineas.append(str(next(otros)))
            continue
        fallos = por_tienda[x]
        if len(fallos) == 1:
            lineas.append(str(fallos[0]))
            continue
        causas = list(dict.fromkeys(f.causa for f in fallos))
        n = f"{len(fallos)} discos sin actualizar"
        if len(causas) == 1:
            lineas.append(f"{x}: {causas[0]}. {n}.")
        else:
            lineas.append(f"{x}: {n} ({'; '.join(causas[:3])}{'…' if len(causas) > 3 else ''}).")
    return lineas


def _guardar_disco(con, d, busquedas, errores, log, avance=None, parar=None):
    """Guarda los resultados de un disco. Devuelve True si se paró a mitad
    (los resultados guardados hasta entonces se quedan, pero no se cuentan
    como búsqueda completa ni se aparta el disco)."""
    imagenes_tienda = []  # plan B para la portada
    for i, (tienda, futuro) in enumerate(busquedas):
        if parar and parar():   # lo que quede de este disco lo cancela el finally de actualizar
            return True
        if avance:
            avance(i, tienda.NOMBRE)   # en qué tienda se espera ahora y cuántas van
        try:
            ofertas = futuro.result()
        except Exception as e:  # una tienda caída no debe parar el resto
            errores.append(ErrorTienda(tienda.NOMBRE, f"{d['artista']} – {d['titulo']}", causa_legible(e)))
            log(f"  ERROR {errores[-1]}" + ("" if errores[-1].causa == str(e) else f" [{e}]"))
            continue
        imagenes_tienda += [(o["imagen"], tienda.NOMBRE) for o in ofertas if o.get("imagen")]
        try:
            # La búsqueda tarda; el disco puede haberse borrado mientras tanto.
            if not db.existe_disco(con, d["id"]):
                return
            for o in ofertas:
                db.guardar_oferta(con, d["id"], o)
            db.marcar_desaparecidas(con, d["id"], tienda.NOMBRE, {o["producto_id"] for o in ofertas})
            # Se guarda ya: no dejar la base bloqueada mientras se espera a la tienda
            # siguiente (las lentas tardan bastante y la web no podría escribir).
            con.commit()
        except sqlite3.IntegrityError:
            con.rollback()  # borrado justo entre la comprobación y el guardado
            return
        except sqlite3.OperationalError as e:
            # Base ocupada, disco lleno…: se pierde lo de esta tienda, no la actualización entera
            con.rollback()
            errores.append(ErrorTienda(tienda.NOMBRE, f"{d['artista']} – {d['titulo']}",
                                       f"no se han podido guardar sus resultados ({e})"))
            log(f"  ERROR {errores[-1]}")
            continue
        log(f"{d['artista']} – {d['titulo']} @ {tienda.NOMBRE}: {len(ofertas)} resultado(s)")
    con.execute("UPDATE discos SET ultima_busqueda=? WHERE id=?", (db.ahora(), d["id"]))
    con.commit()
    # Un fallo con la portada no se cuenta como error: se reintenta en otra actualización.
    for aviso in (portadas.actualizar_portada(con, d, imagenes_tienda), portadas.actualizar_anio(con, d)):
        if aviso:
            log(f"  AVISO {aviso}")


def a_centimos(texto):
    texto = (texto or "").strip().replace("€", "").replace(",", ".")
    return round(float(texto) * 100) if texto else None


def importar(con, ruta):
    n = 0
    for linea in open(ruta, encoding="utf-8"):
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        linea, _, precio = linea.partition(";")
        for sep in (" – ", " - "):
            if sep in linea:
                artista, titulo = linea.split(sep, 1)
                db.anadir_disco(con, artista, titulo, a_centimos(precio))
                n += 1
                break
        else:
            print(f"Ignorada (falta ' - '): {linea}")
    print(f"{n} disco(s) importados.")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    con = db.conectar()
    cmd = argv[0]
    if cmd == "actualizar":
        errores = actualizar(con)
        if errores:
            print("\nErrores:\n  " + "\n  ".join(agrupar_errores(errores)))
        sys.exit(1 if errores else 0)
    elif cmd == "anadir" and len(argv) >= 3:
        db.anadir_disco(con, argv[1], argv[2], a_centimos(argv[3]) if len(argv) > 3 else None)
        print("Añadido.")
    elif cmd == "importar" and len(argv) == 2:
        importar(con, argv[1])
    elif cmd == "web":
        import web
        web.servir()
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv[1:])
