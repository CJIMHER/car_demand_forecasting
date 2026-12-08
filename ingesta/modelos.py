"""Modelo a modelo: oferta, demanda y tendencia de cada modelo, por tipo (panel_modelo, contrato del panel).

Lo leen Ventas («Modelo a modelo») y la subpestaña Tendencia de Marketing («Candidatos para las próximas campañas»).
Solo lee tablas ya calculadas; nada personal:
- Oferta (Mercado, panel_mercado_modelo de la provincia del concesionario y panel_mercado_competidor, del último día
  calculado): nuestras unidades publicadas y las del mercado, la mediana de nuestros precios y la del mercado. Con la
  web de la marca en pausa, el precálculo sigue con los últimos datos: `mercado_dia` dice de cuándo son.
- Demanda (Walcu): leads de las campañas del modelo (el modelo sale del nombre de la campaña, config/campanas.yaml),
  negociaciones abiertas y ventas cerradas (walcu_negociaciones_semana) de las 4 últimas semanas cargadas, de las 4
  anteriores (para la tendencia) y del año en curso (semanas cuyo jueves cae en él), y las ventas de las últimas 26
  semanas (cobertura del stock). Sin datos de una fuente, NULL (no 0).
- Tendencia (Google Trends, la última entrega de gtrends_semana): búsquedas del propio modelo, media de las 4 últimas
  semanas y de las 12 anteriores (con varias comparaciones, la media de cada una).

Lo rehacen referencias_meta.actualizar (cargas de Walcu, descargas de Meta), el precálculo de Mercado y la carga de
Google Trends.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg

from ingesta import campanas as cmp
from ingesta import concesionario as cc

TIPOS = ("VN", "VO")
SEMANAS = 4                    # «últimas 4 semanas»
SEMANAS_VENTAS = 26            # ventas de los últimos 6 meses, para la cobertura del stock
TRENDS_RECIENTE, TRENDS_BASE = 4, 12
SIN_MODELO = "(sin modelo)"
COLUMNAS = ("tipo", "modelo", "stock_propio", "stock_mercado", "precio_propio_cents", "precio_mercado_cents",
            "mercado_dia", "ventas_6m", "leads_4s", "leads_4s_ant", "leads_anio", "negociaciones_4s",
            "negociaciones_4s_ant", "negociaciones_anio", "ventas_4s", "ventas_4s_ant", "ventas_anio", "walcu_hasta",
            "negociaciones_hasta", "atencion_4s", "atencion_12s", "trends_dia", "dias_propio", "dias_propio_cota")
UNA_SEMANA = timedelta(days=7)


def _nombre(catalogo: dict[str, str], valor: str) -> str:
    """El nombre del catálogo (config/versiones.yaml) si lo reconoce; si no, tal cual."""
    return catalogo.get(cmp.compacto(valor), str(valor).strip())


def _jueves_en(semana: date, anio: int) -> bool:
    return (semana + timedelta(days=3)).year == anio


def _ventanas(semanas: list[date], hoy: date) -> tuple[list[date], list[date], list[date], list[date], date] | None:
    """(4 últimas, 4 anteriores, del año en curso, 26 últimas, última) de las semanas con datos ya terminadas."""
    semanas = [s for s in semanas if s + timedelta(days=6) < hoy]
    if not semanas:
        return None
    ultima = max(semanas)
    serie = [ultima - UNA_SEMANA * i for i in range(SEMANAS_VENTAS)]
    anio = (ultima + timedelta(days=3)).year
    del_anio = [s for s in semanas if _jueves_en(s, anio)]
    return serie[:SEMANAS], serie[SEMANAS:2 * SEMANAS], del_anio, serie, ultima


def calcular(pg: psycopg.Connection, conc: cc.Concesionario, campanas: cmp.Campanas | None = None,
             hoy: date | None = None) -> list[dict]:
    campanas = campanas or cmp.cargar()
    hoy = hoy or datetime.now(ZoneInfo("Europe/Madrid")).date()
    catalogo = campanas.catalogo
    filas: dict[tuple[str, str], dict] = {}

    def fila(tipo: str, modelo: str) -> dict:
        return filas.setdefault((tipo, modelo), {"tipo": tipo, "modelo": modelo, **{c: None for c in COLUMNAS[2:]}})

    # ---- oferta: Mercado (provincia del concesionario), último día calculado
    dia_m = pg.execute("SELECT max(dia) FROM panel_mercado_modelo WHERE zona = 'provincia'").fetchone()[0]
    if dia_m is not None:
        for tipo, modelo, anuncios, propios, mediana, dias, cota in pg.execute(
                """SELECT tipo, modelo, anuncios, coalesce(propios, 0), precio_mediano_cents, dias_mediana_propios,
                          dias_cota_propios FROM panel_mercado_modelo WHERE zona = 'provincia' AND dia = %s""", (dia_m,)):
            f = fila(tipo, _nombre(catalogo, modelo))
            f.update(stock_mercado=int(anuncios), stock_propio=int(propios), precio_mercado_cents=mediana,
                     mercado_dia=dia_m, dias_propio=dias, dias_propio_cota=cota)
        nuestros: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        for tipo, modelo, n, mediana in pg.execute(
                """SELECT tipo, modelo, n_precio, precio_mediano_cents FROM panel_mercado_competidor
                   WHERE dia = (SELECT max(dia) FROM panel_mercado_competidor) AND es_propio AND acabado IS NULL
                         AND precio_mediano_cents IS NOT NULL"""):
            a = nuestros[(tipo, _nombre(catalogo, modelo))]
            a[0] += int(n) * int(mediana)
            a[1] += int(n)
        for (tipo, modelo), (suma, n) in nuestros.items():
            if (tipo, modelo) in filas and n:
                filas[(tipo, modelo)]["precio_propio_cents"] = round(suma / n)
    # ---- demanda: leads por el modelo de la campaña
    leads: dict[tuple[date, str, str], int] = defaultdict(int)
    sem_leads = sorted({s for (s,) in pg.execute("SELECT DISTINCT semana FROM walcu_campana_semana_vigente")})
    for s, camp, tipo, n in pg.execute("SELECT semana, campana, tipo, leads FROM walcu_campana_semana_vigente"):
        if conc.otra_marca(camp) or conc.otra_empresa(camp):
            continue
        c = campanas.clasificar(camp)
        if c.ok and c.tipo == "modelo" and c.modelo:
            leads[(s, tipo, _nombre(catalogo, c.modelo))] += int(n)
    # ---- negociaciones abiertas y ventas cerradas
    negs: dict[tuple[date, str, str, str], int] = defaultdict(int)
    sem_negs = sorted({s for (s,) in pg.execute("SELECT DISTINCT semana FROM walcu_negociaciones_semana_vigente")})
    for s, fecha, tipo, modelo, n in pg.execute(
            "SELECT semana, fecha, tipo, modelo, n FROM walcu_negociaciones_semana_vigente"):
        if modelo != SIN_MODELO:
            negs[(s, fecha, tipo, _nombre(catalogo, modelo))] += int(n)
    for (_, tipo, modelo) in leads:
        fila(tipo, modelo)
    for (_, _, tipo, modelo) in negs:
        fila(tipo, modelo)
    # ---- tendencia: Google Trends, la última entrega, la serie del propio modelo
    entrega = pg.execute("SELECT max(fecha_descarga) FROM gtrends_semana").fetchone()[0]
    if entrega is not None:
        series: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
        for comp, modelo, semana, valor in pg.execute(
                "SELECT comparacion, modelo, semana, valor FROM gtrends_semana WHERE fecha_descarga = %s AND es_modelo",
                (entrega,)):
            series[(_nombre(catalogo, modelo), comp)][semana] = float(valor)
        por_modelo: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for (modelo, _), serie in series.items():
            semanas = sorted(serie)
            if len(semanas) >= TRENDS_RECIENTE + TRENDS_BASE:
                rec = [serie[s] for s in semanas[-TRENDS_RECIENTE:]]
                base = [serie[s] for s in semanas[-TRENDS_RECIENTE - TRENDS_BASE:-TRENDS_RECIENTE]]
                por_modelo[modelo].append((sum(rec) / len(rec), sum(base) / len(base)))
        for modelo, pares in por_modelo.items():
            for tipo in TIPOS:
                if (tipo, modelo) in filas or tipo == "VN":        # un modelo solo de Trends, en VN
                    f = fila(tipo, modelo)
                    f.update(atencion_4s=sum(p[0] for p in pares) / len(pares),
                             atencion_12s=sum(p[1] for p in pares) / len(pares), trends_dia=entrega)
    # ---- demanda de cada modelo (también de los que solo salen en Mercado o en Trends)
    vl, vn = _ventanas(sem_leads, hoy), _ventanas(sem_negs, hoy)
    for (tipo, modelo), f in filas.items():
        if vl:
            cuatro, antes, anio, _, ultima = vl
            f.update(leads_4s=sum(leads.get((s, tipo, modelo), 0) for s in cuatro),
                     leads_4s_ant=sum(leads.get((s, tipo, modelo), 0) for s in antes),
                     leads_anio=sum(leads.get((s, tipo, modelo), 0) for s in anio), walcu_hasta=ultima + timedelta(days=6))
        if vn:
            cuatro, antes, anio, seis, ultima = vn

            def suma(semanas, fecha, t=tipo, m=modelo):
                return sum(negs.get((s, fecha, t, m), 0) for s in semanas)
            f.update(negociaciones_4s=suma(cuatro, "apertura"), negociaciones_4s_ant=suma(antes, "apertura"),
                     negociaciones_anio=suma(anio, "apertura"), ventas_4s=suma(cuatro, "cierre_vendida"),
                     ventas_4s_ant=suma(antes, "cierre_vendida"), ventas_anio=suma(anio, "cierre_vendida"),
                     ventas_6m=suma(seis, "cierre_vendida"), negociaciones_hasta=ultima + timedelta(days=6))
    return sorted(filas.values(), key=lambda f: (f["tipo"], f["modelo"]))


def actualizar(pg: psycopg.Connection, conc: cc.Concesionario | None = None,
               campanas: cmp.Campanas | None = None, hoy: date | None = None) -> dict:
    """Rehace panel_modelo (origen real) con el día de hoy."""
    hoy = hoy or datetime.now(ZoneInfo("Europe/Madrid")).date()
    filas = calcular(pg, conc or cc.cargar(), campanas, hoy)
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("DELETE FROM panel_modelo WHERE origen = 'real'")
        if filas:
            cur.executemany(f"INSERT INTO panel_modelo (dia, origen, {', '.join(COLUMNAS)}) "
                            f"VALUES (%s, 'real', {', '.join(['%s'] * len(COLUMNAS))})",
                            [(hoy, *(f[c] for c in COLUMNAS)) for f in filas])
    return {"modelos": len(filas)}


def leer(pg: psycopg.Connection, origen: str | None) -> tuple[date | None, list[dict]]:
    if origen is None:
        return None, []
    dia = pg.execute("SELECT max(dia) FROM panel_modelo WHERE origen = %s", (origen,)).fetchone()[0]
    if dia is None:
        return None, []
    return dia, [dict(zip(COLUMNAS, f)) for f in pg.execute(
        f"SELECT {', '.join(COLUMNAS)} FROM panel_modelo WHERE origen = %s AND dia = %s ORDER BY tipo, modelo",
        (origen, dia))]
