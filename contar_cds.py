"""Cuenta los CD en venta de cada vendedor de Discogs de CD Tracker.

Usa la misma consulta (y el mismo token) que la propia app: una petición por
vendedor, unos 80 segundos en total. Es un recuento aproximado: la búsqueda
q=CD de Discogs devuelve los artículos con "CD" en el formato y, a veces, alguno más.

Uso (junto a cdtracker.py):   python3 contar_cds.py
Genera además cds_por_tienda.csv
"""
import csv
import sys
import urllib.error

from tiendas import CIUDADES, discogs


def main():
    if not discogs.hay_token():
        sys.exit(f"Falta el token de Discogs (ver {discogs.ARCHIVO_TOKEN.name} o DISCOGS_TOKEN).")
    tiendas = sorted((v for v in vars(discogs).values() if isinstance(v, discogs.TiendaDiscogs)),
                     key=lambda t: t.NOMBRE.lower())
    filas, fallos = [], []
    for i, t in enumerate(tiendas, 1):
        try:
            datos = t._get(t._ruta(), {"status": "For Sale", "q": "CD", "per_page": 1})
            filas.append((t.NOMBRE, CIUDADES.get(t.NOMBRE, ""), t.vendedor, (datos.get("pagination") or {}).get("items", 0)))
        except (urllib.error.URLError, RuntimeError, ValueError) as e:
            fallos.append((t.NOMBRE, t.vendedor, str(e)))
        print(f"\r{i}/{len(tiendas)}", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    filas.sort(key=lambda f: -f[3])
    ancho = max(len(f[0]) for f in filas)
    for n, c, v, k in filas:
        print(f"{k:>7,}  {n:<{ancho}}  {c}".replace(",", "."))
    print(f"{sum(f[3] for f in filas):>7,}  TOTAL ({len(filas)} vendedores)".replace(",", "."))
    for n, v, e in fallos:
        print(f"   FALLO  {n} ({v}): {e}")
    with open("cds_por_tienda.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tienda", "ciudad", "vendedor_discogs", "cds"])
        w.writerows(filas)


if __name__ == "__main__":
    main()
