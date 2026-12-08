"""Dirección: meses por canal y tipo (panel_direccion_mes) y vendedores por mes (panel_vendedor_mes).

Por fechas de calendario, como la comparación anual (ingesta/comparacion_anual.py, de la que lee los mismos hechos):
gasto del mes, leads, negociaciones ABIERTAS en el mes y ventas CERRADAS en él, por canal (Meta, Google Ads y otros) y
tipo. Las negociaciones y las ventas, por el mes de su fecha real (la columna mes de walcu_negociaciones_semana; las
cargas antiguas sin mes, por el jueves de la semana); los leads llegan por semanas: cada una, en el mes de su jueves.
Google Ads, por mes de factura (o el gasto real cuando lo haya).

Meses: desde enero del año anterior al del corte hasta el mes del corte (este, hasta el corte: periodo «mes»), más el
mismo mes del año anterior hasta el mismo día (periodo «hasta_dia»), para comparar el mes en curso. Sin datos de una
fuente en un mes, NULL (no 0). Otros canales no tienen gasto: solo cuentan para las ventas totales.

Los parámetros de negocio (objetivo, presupuesto, margen, costes) no están aquí: los aplica el panel con el valor
de cada mes (analitica/direccion.py), para que un cambio de Dirección se vea en el momento.

Lo llaman referencias_meta.actualizar (con cada carga de Walcu, de Google Ads y la descarga de Meta) y, los
vendedores, make walcu-vendedores-cargar.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta

import psycopg

from ingesta import campanas as cmp
from ingesta import comparacion_anual as ca
from ingesta import concesionario as cc

CANALES = ("meta", "google_ads", "otros")
COLUMNAS = ("mes", "periodo", "hasta", "canal", "tipo", "gasto_cents", "fuente_gasto", "leads", "negociaciones",
            "ventas", "semanas", "semanas_walcu", "semanas_negociaciones")
COLUMNAS_VENDEDOR = ("mes", "vendedor", "tipo", "negociaciones", "vendidas")


def fin_de_mes(m: date) -> date:
    return m.replace(day=calendar.monthrange(m.year, m.month)[1])


def meses(corte: date) -> list[tuple[date, str, date]]:
    """(mes, periodo, hasta) de cada fila: de enero del año anterior al mes del corte, y el mes del corte un año antes
    hasta el mismo día."""
    salida = []
    m = date(corte.year - 1, 1, 1)
    while m <= corte:
        salida.append((m, "mes", min(fin_de_mes(m), corte)))
        m = fin_de_mes(m) + timedelta(days=1)
    anterior = corte.replace(day=1, year=corte.year - 1)
    salida.append((anterior, "hasta_dia", ca.mismo_dia(corte, corte.year - 1)))
    return salida


def calcular(pg: psycopg.Connection, campanas: cmp.Campanas, cruce, conc: cc.Concesionario) -> tuple[date | None, list[dict]]:
    """(corte, filas de panel_direccion_mes)."""
    h = ca.hechos(pg, campanas, cruce, conc)
    if h.corte is None:
        return None, []
    filas = []
    for mes, periodo, hasta in meses(h.corte):
        for f in ca.sumar(h, mes, hasta, [mes], CANALES):
            if f["tipo"] != ca.SIN_ASIGNAR:
                filas.append({"mes": mes, "periodo": periodo, "hasta": hasta, **f})
    return h.corte, filas


def actualizar(pg: psycopg.Connection, campanas: cmp.Campanas, cruce, conc: cc.Concesionario) -> dict:
    """Rehace panel_direccion_mes (origen real)."""
    corte, filas = calcular(pg, campanas, cruce, conc)
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("DELETE FROM panel_direccion_mes WHERE origen = 'real'")
        if filas:
            cur.executemany(f"INSERT INTO panel_direccion_mes (dia, origen, {', '.join(COLUMNAS)}) "
                            f"VALUES (%s, 'real', {', '.join(['%s'] * len(COLUMNAS))})",
                            [(corte, *(f[c] for c in COLUMNAS)) for f in filas])
    return {"corte": corte.isoformat() if corte else None, "filas": len(filas),
            "vendedores": actualizar_vendedores(pg)}


def calcular_vendedores(pg: psycopg.Connection) -> tuple[date | None, list[dict]]:
    """Negociaciones abiertas y vendidas por mes (el de la fecha real; las cargas antiguas sin mes, el del jueves de la
    semana), vendedor y tipo."""
    suma: dict[tuple[date, str, str], list[int]] = defaultdict(lambda: [0, 0])
    ultima = None
    for s, m, v, t, n, k in pg.execute("SELECT semana, mes, vendedor, tipo, negociaciones, vendidas "
                                       "FROM walcu_vendedor_semana_vigente"):
        a = suma[(m or ca.jueves(s).replace(day=1), v, t)]
        a[0] += int(n)
        a[1] += int(k)
        ultima = s if ultima is None or s > ultima else ultima
    if ultima is None:
        return None, []
    return ultima + timedelta(days=6), [{"mes": m, "vendedor": v, "tipo": t, "negociaciones": n, "vendidas": k}
                                        for (m, v, t), (n, k) in sorted(suma.items())]


def actualizar_vendedores(pg: psycopg.Connection) -> int:
    dia, filas = calcular_vendedores(pg)
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("DELETE FROM panel_vendedor_mes WHERE origen = 'real'")
        if filas:
            cur.executemany(f"INSERT INTO panel_vendedor_mes (dia, origen, {', '.join(COLUMNAS_VENDEDOR)}) "
                            f"VALUES (%s, 'real', {', '.join(['%s'] * len(COLUMNAS_VENDEDOR))})",
                            [(dia, *(f[c] for c in COLUMNAS_VENDEDOR)) for f in filas])
    return len(filas)


def leer(pg: psycopg.Connection, origen: str | None) -> tuple[date | None, list[dict]]:
    if origen is None:
        return None, []
    dia = pg.execute("SELECT max(dia) FROM panel_direccion_mes WHERE origen = %s", (origen,)).fetchone()[0]
    if dia is None:
        return None, []
    return dia, [dict(zip(COLUMNAS, f)) for f in pg.execute(
        f"SELECT {', '.join(COLUMNAS)} FROM panel_direccion_mes WHERE origen = %s AND dia = %s "
        "ORDER BY mes, periodo, canal, tipo", (origen, dia))]


def leer_vendedores(pg: psycopg.Connection, origen: str | None) -> tuple[date | None, list[dict]]:
    if origen is None:
        return None, []
    dia = pg.execute("SELECT max(dia) FROM panel_vendedor_mes WHERE origen = %s", (origen,)).fetchone()[0]
    if dia is None:
        return None, []
    return dia, [dict(zip(COLUMNAS_VENDEDOR, f)) for f in pg.execute(
        f"SELECT {', '.join(COLUMNAS_VENDEDOR)} FROM panel_vendedor_mes WHERE origen = %s AND dia = %s "
        "ORDER BY mes, vendedor, tipo", (origen, dia))]
