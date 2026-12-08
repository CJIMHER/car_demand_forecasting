"""Comparación anual por fechas, como la cuentan Walcu y Meta (panel_comparacion_anual; bloque de Marketing y Dirección).

Por fechas de calendario, no por cohorte: gasto del periodo, leads por semana del lead, negociaciones ABIERTAS en el
periodo y ventas CERRADAS en él. Las referencias por cohorte (mes del lead) siguen en panel_referencia_meta y
panel_gads_mes: las dos formas valen, con nombres distintos en el panel.

Periodos. El corte es el último día con datos de Meta y de Walcu a la vez (el menor de los dos; con solo uno, ese):
- año en curso, del 1 de enero al corte (periodo «hasta_dia»);
- año anterior, del 1 de enero al mismo día (hasta_dia) y entero (completo).
Walcu llega por semanas: una semana de leads cuenta en el periodo si su jueves cae dentro (como el mes de Google Ads).
Las negociaciones y las ventas llevan además el mes de su fecha real (una semana que cruza dos meses viene en dos
filas): cuentan en el periodo si el día central de su tramo (la semana recortada a su mes) cae dentro, de modo que un
mes entero tiene exactamente las de sus días. Las cargas antiguas sin mes cuentan, como antes, por el jueves.

Canales y tipos:
- Meta: gasto diario de la API (campanas_meta_dia_vigente) por fechas. Tipo por el nombre de la campaña
  (Campanas.tipo_gasto, config/campanas.yaml); si no lo dice, por el tipo de sus leads de Walcu en todas sus semanas
  (panel_campana_semana, que rehace antes referencias_meta.py); sin leads, «sin_asignar» (el panel lo enseña). Otras
  marcas, empresas del grupo y posventa (propio.palabras_excluidas), fuera. Leads y negociaciones de los orígenes de
  origenes_meta (config/campanas_walcu.yaml: Facebook).
- Google Ads: facturas por mes de factura (o el gasto real cuando lo haya; ingesta/gads.py). Leads y negociaciones de
  las webs del grupo y «Google Ads» (google_ads.origenes y patrones de config/concesionario.yaml).

Sin datos de una fuente en un periodo, NULL (no 0). Lo llama referencias_meta.actualizar.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import psycopg

from ingesta import campanas as cmp
from ingesta import concesionario as cc
from ingesta import gads

CANALES = ("meta", "google_ads")
TIPOS = ("VN", "VO")
SIN_ASIGNAR = "sin_asignar"
ZONA = "Europe/Madrid"
COLUMNAS = ("anio", "periodo", "desde", "hasta", "canal", "tipo", "gasto_cents", "fuente_gasto", "leads",
            "negociaciones", "ventas", "semanas", "semanas_walcu", "semanas_negociaciones")


def jueves(semana: date) -> date:
    return semana + timedelta(days=3)


def mismo_dia(d: date, anio: int) -> date:
    try:
        return d.replace(year=anio)
    except ValueError:                       # 29 de febrero
        return d.replace(year=anio, day=28)


def periodos(corte: date) -> list[tuple[int, str, date, date]]:
    a = corte.year
    return [(a - 1, "completo", date(a - 1, 1, 1), date(a - 1, 12, 31)),
            (a - 1, "hasta_dia", date(a - 1, 1, 1), mismo_dia(corte, a - 1)),
            (a, "hasta_dia", date(a, 1, 1), corte)]


@dataclass
class Hechos:
    """Lo que leen la comparación anual y Dirección (ingesta/direccion.py), ya por canal y tipo."""
    gasto_dia: dict[tuple[date, str], int]                 # (día, campaña de Meta) → céntimos
    partes: dict[str, dict[str, float]]                    # campaña → parte de su gasto de cada tipo
    leads: dict[tuple[date, str, str], int]                # (semana, canal, tipo); canal meta, google_ads u otros
    negs: dict[tuple[date, date | None, str, str, str], int]   # (semana, mes, apertura | cierre_vendida, canal, tipo)
    semanas_neg: set[date]
    carga: dict[date, date]                                # semana de Walcu → día de carga
    inversion: dict[tuple[date, str], tuple[int, str]]     # (mes, tipo) de Google Ads → (céntimos, fuente)
    corte: date | None                                     # lo que cubren Meta y Walcu a la vez


def hechos(pg: psycopg.Connection, campanas: cmp.Campanas, cruce, conc: cc.Concesionario) -> Hechos:
    # ---- Meta: gasto diario por campaña con su nombre vigente
    gasto_dia: dict[tuple[date, str], int] = defaultdict(int)
    titulo: dict[str, tuple[date, str]] = {}
    for dia, cid, nombre, g in pg.execute("SELECT dia, campana_id, campana_nombre, gasto_cents "
                                          "FROM campanas_meta_dia_vigente WHERE nivel = 'campana'"):
        gasto_dia[(dia, cid)] += int(g or 0)
        if nombre and (cid not in titulo or dia >= titulo[cid][0]):
            titulo[cid] = (dia, nombre)
    nombre = {cid: n for cid, (_, n) in titulo.items()}
    leads_camp: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for cid, lvn, lvo in pg.execute("SELECT campana_id, sum(coalesce(leads_vn, 0)), sum(coalesce(leads_vo, 0)) "
                                    "FROM panel_campana_semana WHERE origen = 'real' AND campana_id IS NOT NULL "
                                    "GROUP BY 1"):
        leads_camp[cid] = [int(lvn), int(lvo)]

    def reparto(cid: str) -> dict[str, float]:
        """Parte del gasto de la campaña que va a cada tipo (o a sin_asignar); {} si está excluida."""
        n = nombre.get(cid)
        if conc.otra_marca(n) or conc.otra_empresa(n):
            return {}
        t = campanas.tipo_gasto(n)
        if t:
            return {t: 1.0}
        lvn, lvo = leads_camp.get(cid, [0, 0])
        return {"VN": lvn / (lvn + lvo), "VO": lvo / (lvn + lvo)} if lvn + lvo else {SIN_ASIGNAR: 1.0}
    partes = {cid: reparto(cid) for cid in {c for _, c in gasto_dia}}
    # ---- Walcu: leads por semana, canal y tipo; negociaciones por semana, fecha, canal y tipo
    carga = gads.cargadas(pg)
    leads: dict[tuple[date, str, str], int] = defaultdict(int)
    for s, origen, camp, t, n in pg.execute("SELECT semana, origen, campana, tipo, leads FROM walcu_campana_semana_vigente"):
        if not (conc.otra_marca(camp) or conc.otra_empresa(camp)):
            leads[(s, cruce.canal(origen, conc), t)] += int(n)
    negs: dict[tuple[date, str, str, str], int] = defaultdict(int)
    semanas_neg: set[date] = set()
    for s, m, f, origen, t, n in pg.execute(
            "SELECT semana, mes, fecha, origen, tipo, n FROM walcu_negociaciones_semana_vigente"):
        semanas_neg.add(s)
        negs[(s, m, f, cruce.canal(origen, conc), t)] += int(n)
    # ---- corte: lo que cubren Meta y Walcu a la vez
    fin_meta = max((d for d, _ in gasto_dia), default=None)
    fin_walcu = max((min(s + timedelta(days=6), c - timedelta(days=1)) for s, c in carga.items()), default=None)
    cortes = [d for d in (fin_meta, fin_walcu) if d is not None]
    return Hechos(gasto_dia, partes, leads, negs, semanas_neg, carga, gads.inversion(pg), min(cortes) if cortes else None)


def dia_central(semana: date, mes: date | None) -> date:
    """El día que decide en qué periodo cuenta una fila de negociaciones: el central de la semana recortada a su mes
    (sin mes, carga antigua: el jueves)."""
    if mes is None:
        return jueves(semana)
    siguiente = (mes.replace(day=28) + timedelta(days=4)).replace(day=1)
    desde, hasta = max(semana, mes), min(semana + timedelta(days=6), siguiente - timedelta(days=1))
    return desde + (hasta - desde) // 2


def semanas_de(desde: date, hasta: date) -> set[date]:
    """Las semanas cuyo jueves cae en [desde, hasta]."""
    semanas = set()
    s = desde - timedelta(days=desde.weekday()) - timedelta(days=7)
    while s <= hasta:
        if desde <= jueves(s) <= hasta:
            semanas.add(s)
        s += timedelta(days=7)
    return semanas


def sumar(h: Hechos, desde: date, hasta: date, meses_gads: list[date], canales: tuple[str, ...]) -> list[dict]:
    """Gasto, leads, negociaciones abiertas y ventas cerradas de [desde, hasta] por canal y tipo. `meses_gads`: los
    meses de factura de Google Ads que cuentan. Sin datos de una fuente, None (no 0)."""
    semanas = semanas_de(desde, hasta)
    con_walcu, con_neg = semanas & set(h.carga), semanas & h.semanas_neg
    meta_g: dict[str, float] = defaultdict(float)
    hay_meta = False
    for (d, cid), g in h.gasto_dia.items():
        if desde <= d <= hasta:
            hay_meta = True
            for t, p in h.partes[cid].items():
                meta_g[t] += g * p
    meses = [(m, t) for m, t in h.inversion if m in meses_gads]
    en_periodo: dict[tuple[str, str, str], int] = defaultdict(int)       # (fecha, canal, tipo) → n, por su mes real
    for (s, m, f, canal, t), n in h.negs.items():
        if desde <= dia_central(s, m) <= hasta:
            en_periodo[(f, canal, t)] += n
    filas = []
    for canal in canales:
        for t in TIPOS + ((SIN_ASIGNAR,) if canal == "meta" else ()):
            if canal == "meta":
                gasto, fuente = (round(meta_g.get(t, 0)) if hay_meta else None), ("api" if hay_meta else None)
            elif canal == "google_ads":
                de_t = [h.inversion[k] for k in meses if k[1] == t]
                gasto = sum(c for c, _ in de_t) if meses else None
                fuente = ("gasto_real" if de_t and all(f == "gasto_real" for _, f in de_t)
                          else "facturas" if meses else None)
            else:
                gasto, fuente = None, None
            real = t != SIN_ASIGNAR
            filas.append({
                "canal": canal, "tipo": t, "gasto_cents": gasto, "fuente_gasto": fuente,
                "leads": sum(h.leads.get((s, canal, t), 0) for s in con_walcu) if real and con_walcu else None,
                "negociaciones": en_periodo[("apertura", canal, t)] if real and con_neg else None,
                "ventas": en_periodo[("cierre_vendida", canal, t)] if real and con_neg else None,
                "semanas": len(semanas), "semanas_walcu": len(con_walcu), "semanas_negociaciones": len(con_neg)})
    return filas


def calcular(pg: psycopg.Connection, campanas: cmp.Campanas, cruce, conc: cc.Concesionario,
             hoy: date | None = None) -> tuple[date | None, list[dict]]:
    """(corte, filas de panel_comparacion_anual)."""
    h = hechos(pg, campanas, cruce, conc)
    if h.corte is None:
        return None, []
    filas = []
    for anio, periodo, desde, hasta in periodos(h.corte):
        meses = sorted({m for m, _ in h.inversion if m.year == anio and m <= hasta})
        for f in sumar(h, desde, hasta, meses, CANALES):
            filas.append({"anio": anio, "periodo": periodo, "desde": desde, "hasta": hasta, **f})
    return h.corte, filas


def actualizar(pg: psycopg.Connection, campanas: cmp.Campanas, cruce, conc: cc.Concesionario) -> dict:
    """Rehace panel_comparacion_anual (origen real)."""
    corte, filas = calcular(pg, campanas, cruce, conc)
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("DELETE FROM panel_comparacion_anual WHERE origen = 'real'")
        if filas:
            cur.executemany(f"INSERT INTO panel_comparacion_anual (dia, origen, {', '.join(COLUMNAS)}) "
                            f"VALUES (%s, 'real', {', '.join(['%s'] * len(COLUMNAS))})",
                            [(corte, *(f[c] for c in COLUMNAS)) for f in filas])
    return {"corte": corte.isoformat() if corte else None, "filas": len(filas)}


def leer(pg: psycopg.Connection, origen: str | None) -> tuple[date | None, list[dict]]:
    if origen is None:
        return None, []
    dia = pg.execute("SELECT max(dia) FROM panel_comparacion_anual WHERE origen = %s", (origen,)).fetchone()[0]
    if dia is None:
        return None, []
    return dia, [dict(zip(COLUMNAS, f)) for f in pg.execute(
        f"SELECT {', '.join(COLUMNAS)} FROM panel_comparacion_anual WHERE origen = %s AND dia = %s "
        "ORDER BY anio, periodo, canal, tipo", (origen, dia))]
