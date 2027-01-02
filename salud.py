"""Tiendas que parecen haberse roto: antes daban resultados y de pronto ninguno.

Cuando una tienda cambia su web, su buscador no suele dar error: simplemente no encuentra nada, y sin
este aviso parecería que lo ha agotado todo. Tras cada actualización completa se compara lo que ha
encontrado cada tienda con los discos que encontraba la última vez que iba bien."""
import json
from datetime import datetime, timedelta

import db

MIN_DISCOS = 3        # con uno o dos discos, que dejen de estar es lo más normal: se han vendido
VACIAS_AVISO = 2      # actualizaciones seguidas sin nada para avisar (una sola puede ser un mal rato)
FALLIDAS_AVISO = 3    # y seguidas fallando con todos los discos
MEMORIA = timedelta(days=60)   # la primera vez, hasta cuándo se mira atrás para saber qué tenía


def _antes(con, tienda):
    """Estado guardado de la tienda. Si aún no hay, lo que se sabe de ella por sus ofertas."""
    fila = con.execute("SELECT * FROM salud_tiendas WHERE tienda=?", (tienda,)).fetchone()
    if fila:
        return {**dict(fila), "discos": set(json.loads(fila["discos"]))}
    desde = (datetime.now() - MEMORIA).isoformat()
    ofertas = con.execute("SELECT disco_id, visto FROM ofertas WHERE tienda=? AND visto>=?", (tienda, desde)).fetchall()
    return {"tienda": tienda, "discos": {o["disco_id"] for o in ofertas},
            "fecha": max((o["visto"] for o in ofertas), default=db.ahora()), "vacias": 0, "fallidas": 0}


def anotar(con, resultados):
    """Apunta cómo le ha ido a cada tienda en una actualización completa.
    resultados: {tienda: {id de disco: nº de resultados, o None si falló}}.
    Devuelve las tiendas que con esta pasan a parecer rotas."""
    if all(n is None for por_disco in resultados.values() for n in por_disco.values()):
        return []   # no ha respondido ninguna: lo que falla es la conexión, no las tiendas
    nuevas = []
    for tienda, por_disco in resultados.items():
        e = _antes(con, tienda)
        rota_antes = e["vacias"] >= VACIAS_AVISO or e["fallidas"] >= FALLIDAS_AVISO
        bien = {i for i, n in por_disco.items() if n is not None}
        con_algo = {i for i in bien if por_disco[i]}
        if con_algo:
            # Va bien. De los discos con los que ha fallado no se sabe: se queda lo que se sabía
            e.update(discos=con_algo | (e["discos"] - bien), fecha=db.ahora(), vacias=0, fallidas=0)
        elif not bien:
            e["fallidas"] += 1
        else:
            e["fallidas"] = 0
            if len(e["discos"] & bien) >= MIN_DISCOS:
                e["vacias"] += 1
        con.execute("INSERT OR REPLACE INTO salud_tiendas(tienda, discos, fecha, vacias, fallidas) VALUES (?,?,?,?,?)",
                    (tienda, json.dumps(sorted(e["discos"])), e["fecha"], e["vacias"], e["fallidas"]))
        if not rota_antes and (e["vacias"] >= VACIAS_AVISO or e["fallidas"] >= FALLIDAS_AVISO):
            nuevas.append(tienda)
    con.commit()
    return nuevas


def rotas(con):
    """Las tiendas encendidas que parecen rotas: [{tienda, discos (cuántos tenía de los que
    sigues), fecha (cuándo iba bien), vacias, fallidas}]."""
    apagadas = db.tiendas_apagadas(con)
    seguidos = {r["id"] for r in con.execute("SELECT id FROM discos WHERE sin_resultados IS NULL")}
    salida = []
    for r in con.execute("SELECT * FROM salud_tiendas WHERE vacias>=? OR fallidas>=? ORDER BY tienda COLLATE NOCASE",
                         (VACIAS_AVISO, FALLIDAS_AVISO)).fetchall():
        tenia = len(seguidos & set(json.loads(r["discos"])))
        if r["tienda"] not in apagadas and (r["fallidas"] >= FALLIDAS_AVISO or tenia >= MIN_DISCOS):
            salida.append({**dict(r), "discos": tenia})
    return salida


def dar_por_vista(con, tienda):
    """«Entendido»: se olvida lo que tenía, y no vuelve a avisar hasta que dé resultados y los pierda
    otra vez (o siga fallando otras tantas actualizaciones)."""
    con.execute("UPDATE salud_tiendas SET discos='[]', vacias=0, fallidas=0 WHERE tienda=?", (tienda,))
    con.commit()
