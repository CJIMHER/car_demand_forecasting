"""Google Ads: atribución, inversión por mes y tablas del panel (make referencias-gads).

Atribución (regla del responsable de marketing): cuentan como Google Ads todos los leads, citas y ventas de Walcu que
entran por cualquier web del grupo o por «Google Ads» (google_ads.origenes y patrones de config/concesionario.yaml). Con
web_etiquetada_meta_a_meta, los de la web con etiqueta UTM de Meta pasan a las referencias de Meta
(ingesta/referencias_meta.py). Cuántos son sale del reparto por etiqueta de su semana y tipo
(walcu_web_etiqueta_semana) aplicado al total de walcu_campana_semana: los recuentos por etiqueta vienen de otra
agregación y nunca se usan como totales.

Inversión: las facturas del proveedor (gads_factura), por mes de la factura y sin repartir por semanas. El gasto real,
cuando lo haya, manda sobre ellas (gasto_real).

Un mes son las semanas ISO cuyo jueves cae en él. Está completo si Walcu se cargó con todas sus semanas terminadas y
no es posterior a la última factura cargada (de después no se sabe la inversión: no es 0). Las citas y las ventas van
a la semana del lead (cohorte): provisionales hasta los plazos de config/campanas_walcu.yaml.

Calidad del clic (GA4): por campaña de Google Ads, sesiones, interacción y eventos de lead del último trimestre de
GA4 por grupo de canal (panel_gads_campana).

Rehace panel_gads_mes, panel_gads_etiqueta y panel_gads_campana (contrato del panel); lo llama referencias_meta.actualizar (cargas de
Walcu, descargas de Meta y GA4) y las cargas de facturas y etiquetas.
"""

from __future__ import annotations

import logging
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import psycopg
import yaml

from ingesta import concesionario as cc
from ingesta.campanas import RAIZ, plegar
from ingesta.concesionario import ErrorConfiguracion

TIPOS = ("VN", "VO")
ETIQUETAS = ("google_ads", "meta", "sin_etiqueta", "otros")
CAMPOS = ("leads", "citas", "ventas", "num_inexistente")
UNA_SEMANA = timedelta(days=7)
ZONA = "Europe/Madrid"
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
Clave = tuple[date, str]                    # (semana o mes, tipo)


@dataclass(frozen=True)
class Config:
    ventana_meses: int
    semanas_maduracion: int
    informe: dict


def ruta() -> Path:
    return Path(os.environ.get("CDF_GOOGLE_ADS", RAIZ / "config" / "google_ads.yaml"))


def cargar_config(fichero: Path | None = None) -> Config:
    cfg = yaml.safe_load((fichero or ruta()).read_text(encoding="utf-8")) or {}
    panel = cfg.get("panel") or {}
    for clave in ("ventana_meses", "semanas_maduracion"):
        v = panel.get(clave)
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ErrorConfiguracion(f"config/google_ads.yaml: panel.{clave} tiene que ser un entero ≥ 1")
    return Config(panel["ventana_meses"], panel["semanas_maduracion"], cfg.get("informe") or {})


# --------------------------------------------------------------------------- semanas y meses

def mes_de(semana: date) -> date:
    """El mes del jueves de la semana."""
    return (semana + timedelta(days=3)).replace(day=1)


def trimestre_de(semana: date) -> date:
    m = mes_de(semana)
    return m.replace(month=3 * ((m.month - 1) // 3) + 1)


def siguiente(mes: date) -> date:
    return (mes + timedelta(days=32)).replace(day=1)


def semanas_de(mes: date) -> list[date]:
    s = mes - timedelta(days=mes.weekday())
    salida = []
    while s < siguiente(mes):
        if mes_de(s) == mes:
            salida.append(s)
        s += UNA_SEMANA
    return salida


# --------------------------------------------------------------------------- atribución

def cargadas(pg: psycopg.Connection, vista: str = "walcu_campana_semana_vigente") -> dict[date, date]:
    """Semana → día en que se cargó."""
    return dict(pg.execute(f"SELECT semana, max((fecha_carga AT TIME ZONE %s)::date) FROM {vista} GROUP BY 1",
                           (ZONA,)).fetchall())


def etiquetas_semana(pg: psycopg.Connection) -> dict[Clave, dict[str, dict[str, int]]]:
    salida: dict[Clave, dict[str, dict[str, int]]] = defaultdict(dict)
    for s, t, e, *v in pg.execute(f"SELECT semana, tipo, etiqueta, {', '.join(CAMPOS)} "
                                  "FROM walcu_web_etiqueta_semana_vigente"):
        salida[(s, t)][e] = dict(zip(CAMPOS, v))
    return salida


def _walcu(pg: psycopg.Connection, conc: cc.Concesionario) -> tuple[dict[Clave, dict], dict[Clave, dict]]:
    """(web, resto de orígenes de Google Ads) por semana y tipo, sin otras marcas ni empresas."""
    web: dict[Clave, dict] = defaultdict(lambda: dict.fromkeys(CAMPOS, 0))
    resto: dict[Clave, dict] = defaultdict(lambda: dict.fromkeys(CAMPOS, 0))
    for s, origen, camp, t, *v in pg.execute(f"SELECT semana, origen, campana, tipo, {', '.join(CAMPOS)} "
                                             "FROM walcu_campana_semana_vigente"):
        o = plegar(origen)
        if not conc.es_google_ads(origen) or conc.otra_marca(camp) or conc.otra_empresa(camp):
            continue
        d = (web if o == plegar(conc.web) else resto)[(s, t)]
        for k, n in zip(CAMPOS, v):
            d[k] += int(n)
    return web, resto


def _parte(total: int, etiquetas: dict[str, dict[str, int]], etiqueta: str, campo: str) -> float:
    """Lo que le toca a la etiqueta de un total de Walcu, con el reparto de su semana y tipo."""
    suma = sum(e[campo] for e in etiquetas.values())
    return total * etiquetas.get(etiqueta, {}).get(campo, 0) / suma if suma else 0.0


def traspaso_meta(pg: psycopg.Connection, conc: cc.Concesionario) -> dict[Clave, dict[str, int]]:
    """Lo que pasa de la web a Meta, por semana y tipo. Vacío con la regla por defecto."""
    if not conc.gads_meta_a_meta:
        return {}
    web, _ = _walcu(pg, conc)
    etiquetas = etiquetas_semana(pg)
    salida = {}
    for k, total in web.items():
        d = {c: round(_parte(total[c], etiquetas.get(k, {}), "meta", c)) for c in CAMPOS}
        if any(d.values()):
            salida[k] = d
    return salida


def leads_semana(pg: psycopg.Connection, conc: cc.Concesionario) -> dict[Clave, dict[str, int]]:
    """Leads, citas, ventas y números inexistentes de Google Ads, por semana y tipo."""
    web, resto = _walcu(pg, conc)
    menos = traspaso_meta(pg, conc)
    return {k: {c: web.get(k, {}).get(c, 0) + resto.get(k, {}).get(c, 0) - menos.get(k, {}).get(c, 0) for c in CAMPOS}
            for k in set(web) | set(resto)}


def sin_etiqueta_semana(pg: psycopg.Connection, conc: cc.Concesionario) -> dict[Clave, float]:
    """Leads de la web sin etiqueta UTM: el total de Walcu por el reparto de la semana. Las semanas con leads y sin
    reparto cargado no salen (no se sabe); las cargadas sin leads de la web valen 0."""
    web, _ = _walcu(pg, conc)
    etiquetas = etiquetas_semana(pg)
    salida = {}
    for s in cargadas(pg):
        for t in TIPOS:
            total = web.get((s, t), {}).get("leads", 0)
            if not total or etiquetas.get((s, t)):
                salida[(s, t)] = _parte(total, etiquetas.get((s, t), {}), "sin_etiqueta", "leads")
    return salida


# --------------------------------------------------------------------------- inversión

def gasto_real(pg: psycopg.Connection) -> dict[Clave, int]:
    """SITIO PREPARADO, sin implementar: el gasto real por mes y tipo (céntimos), de la exportación semanal del
    proveedor o de la cuenta vinculada a GA4. Lo que devuelva manda sobre las facturas de ese mes y tipo."""
    return {}


def inversion(pg: psycopg.Connection) -> dict[Clave, tuple[int, str]]:
    """(mes, tipo) → (céntimos, fuente)."""
    salida = {(m, t): (int(round(x * 100)), "facturas") for m, t, x in pg.execute(
        "SELECT mes, tipo, sum(importe) FROM gads_factura_vigente GROUP BY 1, 2")}
    salida.update({k: (c, "gasto_real") for k, c in gasto_real(pg).items()})
    return salida


# --------------------------------------------------------------------------- calidad del clic (GA4)

SEMANAS_CLIC = 13                    # un trimestre: las últimas semanas cargadas de GA4 por grupo de canal
CLIC = ("sesiones", "sesiones_interaccion", "tiempo_interaccion", "eventos_lead")
LEADS_GA4 = ("lead_nuevos", "lead_segunda_mano", "solicitar_informacion", "click_llamada_email")
RESTO = "(resto de campañas)"
TODAS = "(todas las de Google Ads)"


def calidad_clic(pg: psycopg.Connection, cfg: Config) -> tuple[date | None, date | None, list[tuple]]:
    """Por campaña de Google Ads y tipo, de las últimas 13 semanas cargadas de GA4 (ga4_gads_campana_semana): sesiones,
    con interacción, segundos de interacción y eventos de lead. Las de menos sesiones que sesiones_minimas_campana
    (config/google_ads.yaml) van juntas; y una fila con el grupo google_ads entero."""
    semanas = [s for (s,) in pg.execute("SELECT semana FROM ga4_intencion_carga_vigente WHERE con_grupos ORDER BY 1")]
    semanas = semanas[-SEMANAS_CLIC:]
    if not semanas:
        return None, None, []
    leads = " + ".join(LEADS_GA4)
    sumas: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0] * len(CLIC))
    for vista, clave, filtro in (("ga4_gads_campana_semana_vigente", "campana", ""),
                                 ("ga4_canal_semana_vigente", f"'{TODAS}'", "AND canal = 'google_ads'")):
        for t, c, *v in pg.execute(f"""SELECT tipo, {clave}, sum(sesiones), sum(sesiones_interaccion),
                                              sum(tiempo_interaccion), sum({leads}) FROM {vista}
                                       WHERE semana = ANY(%s) AND tipo IN ('VN', 'VO') {filtro} GROUP BY 1, 2""",
                                    (semanas,)):
            a = sumas[(t, c)]
            for i, x in enumerate(v):
                a[i] += float(x or 0)
    minimo = int(cfg.informe.get("sesiones_minimas_campana", 30))
    juntas: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0] * len(CLIC))
    for (t, c), v in sumas.items():
        destino = juntas[(t, RESTO if c != TODAS and v[0] < minimo else c)]
        for i, x in enumerate(v):
            destino[i] += x
    filas = [(t, c, *(round(x, 1) if i == 2 else int(round(x)) for i, x in enumerate(v)))
             for (t, c), v in sorted(juntas.items()) if v[0] > 0]
    return semanas[0], semanas[-1] + timedelta(days=6), filas


# --------------------------------------------------------------------------- tablas del panel

def actualizar(pg: psycopg.Connection, conc: cc.Concesionario | None = None, cfg: Config | None = None) -> dict:
    """Rehace panel_gads_mes y panel_gads_etiqueta (origen real)."""
    from ingesta import referencias_meta as ref
    conc, cfg = conc or cc.cargar(), cfg or cargar_config()
    cruce = ref.cargar()
    filas, por_etiqueta = [], []
    carga_w, carga_e = cargadas(pg), cargadas(pg, "walcu_web_etiqueta_semana_vigente")
    inv = inversion(pg)
    if conc.hay_google_ads and carga_w and inv:
        leads = leads_semana(pg, conc)
        ultimo, mes = max(m for m, _ in inv), min(mes_de(min(carga_w)), min(m for m, _ in inv))
        while mes <= ultimo:
            semanas = semanas_de(mes)
            if all(s in carga_w and s + timedelta(days=6) < carga_w[s] for s in semanas):
                madura = all((carga_w[s] - (s + timedelta(days=6))).days >= 7 * cfg.semanas_maduracion for s in semanas)
                for t in TIPOS:
                    con = [s for s in semanas if leads.get((s, t), {}).get("leads")]
                    cents, fuente = inv.get((mes, t), (0, "facturas"))
                    filas.append((mes, t, cents, fuente,
                                  *(sum(leads.get((s, t), {}).get(c, 0) for s in semanas) for c in CAMPOS),
                                  all(cruce.completas(s, carga_w[s])[0] for s in con),
                                  all(cruce.completas(s, carga_w[s])[1] for s in con), madura))
            mes = siguiente(mes)
    if conc.hay_google_ads:
        sumas: dict[tuple, dict] = defaultdict(lambda: dict.fromkeys(CAMPOS, 0))
        abiertas: set[Clave] = set()
        for (s, t), etiquetas in etiquetas_semana(pg).items():
            if not cruce.completas(s, carga_e[s])[0]:
                abiertas.add((trimestre_de(s), t))
            for e, v in etiquetas.items():
                for c in CAMPOS:
                    sumas[(trimestre_de(s), t, e)][c] += v[c]
        por_etiqueta = [(q, t, e, *(v[c] for c in CAMPOS), (q, t) not in abiertas)
                        for (q, t, e), v in sorted(sumas.items())]
    dia = max([*carga_w.values(), *carga_e.values()], default=None)
    desde_c, hasta_c, clic = calidad_clic(pg, cfg)
    with pg.transaction(), pg.cursor() as cur:
        cur.execute("DELETE FROM panel_gads_campana WHERE origen = 'real'")
        if clic:
            cur.executemany("INSERT INTO panel_gads_campana (dia, origen, desde, hasta, tipo, campana, "
                            f"{', '.join(CLIC)}) VALUES (%s, 'real', %s, %s, %s, %s, %s, %s, %s, %s)",
                            [(hasta_c, desde_c, hasta_c, *f) for f in clic])
        for tabla, cols, datos in (
                ("panel_gads_mes", ("mes", "tipo", "inversion_cents", "fuente_inversion", *CAMPOS, "citas_completas",
                                    "ventas_completas", "madura"), filas),
                ("panel_gads_etiqueta", ("trimestre", "tipo", "etiqueta", *CAMPOS, "citas_completas"), por_etiqueta)):
            cur.execute(f"DELETE FROM {tabla} WHERE origen = 'real'")
            if datos:
                cur.executemany(f"INSERT INTO {tabla} (dia, origen, {', '.join(cols)}) VALUES (%s, 'real', "
                                f"{', '.join(['%s'] * len(cols))})", [(dia, *f) for f in datos])
    return {"meses": len({f[0] for f in filas}), "trimestres": len({f[0] for f in por_etiqueta}),
            "campanas_ga4": len(clic)}


# --------------------------------------------------------------------------- lectura (panel e informe)

def _leer(pg: psycopg.Connection, tabla: str, cols: tuple[str, ...], origen: str | None) -> list[dict]:
    return [dict(zip(cols, f)) for f in pg.execute(
        f"SELECT {', '.join(cols)} FROM {tabla} WHERE origen = %s AND dia = "
        f"(SELECT max(dia) FROM {tabla} WHERE origen = %s) ORDER BY 1, 2, 3", (origen, origen))]


def leer_meses(pg: psycopg.Connection, origen: str | None) -> list[dict]:
    return _leer(pg, "panel_gads_mes", ("mes", "tipo", "inversion_cents", "fuente_inversion", *CAMPOS, "citas_completas",
                                        "ventas_completas", "madura"), origen)


def leer_etiquetas(pg: psycopg.Connection, origen: str | None) -> list[dict]:
    return _leer(pg, "panel_gads_etiqueta", ("trimestre", "tipo", "etiqueta", *CAMPOS, "citas_completas"), origen)


def sumar(filas: list[dict]) -> dict:
    """Sumas y costes en euros (None sin nada entre lo que dividir)."""
    r = {k: sum(f[k] for f in filas) for k in ("inversion_cents", *CAMPOS)}
    euros = r["inversion_cents"] / 100
    r.update(inversion=euros, citas_prov=any(not f["citas_completas"] for f in filas),
             ventas_prov=any(not f["ventas_completas"] for f in filas),
             **{f"coste_{c}": euros / r[k] if r[k] else None
                for c, k in (("lead", "leads"), ("cita", "citas"), ("venta", "ventas"))})
    return r


def ventana(filas: list[dict], n: int) -> list[date]:
    """Los `n` últimos meses completos."""
    return sorted({f["mes"] for f in filas})[-n:]


def referencias(filas: list[dict], tipo: str) -> list[dict]:
    """Los dos últimos años con meses maduros: cada uno, de su primer mes al último maduro seguido. `tipo` «todo»:
    VN y VO."""
    de_tipo = [f for f in filas if tipo in ("todo", f["tipo"])]
    salida = []
    for anio in sorted({f["mes"].year for f in de_tipo if f["madura"]})[-2:]:
        meses = []
        for m in sorted({f["mes"] for f in de_tipo if f["mes"].year == anio}):
            if not all(f["madura"] for f in de_tipo if f["mes"] == m):
                break
            meses.append(m)
        if meses:
            salida.append({"anio": anio, "meses": meses,
                           "periodo": str(anio) if len(meses) == 12 else f"{anio} ({periodo(meses)})",
                           **sumar([f for f in de_tipo if f["mes"] in meses])})
    return salida


def periodo(meses: list[date]) -> str:
    a, b = (MESES[m.month - 1] for m in (meses[0], meses[-1]))
    return a if len(meses) == 1 else f"{a}-{b}"


def informe(pg: psycopg.Connection) -> str:
    def n(x, euros=False):
        return "—" if x is None else f"{x:,.0f}".replace(",", ".") + (" €" if euros else "")

    filas = leer_meses(pg, "real")
    if not filas:
        return ("Sin referencias de Google Ads: hacen falta facturas (make gads-cargar), Walcu cargado y "
                "google_ads.origenes en config/concesionario.yaml.")
    L = [f"{'':<18}{'Inversión':>12}{'Leads':>8}{'Citas':>8}{'Ventas':>8}{'€/lead':>10}{'€/cita':>10}{'€/venta':>10}"]
    for t in TIPOS:
        for r in referencias(filas, t):
            L.append(f"{t + ' ' + r['periodo']:<18}{n(r['inversion'], True):>12}{n(r['leads']):>8}{n(r['citas']):>8}"
                     f"{n(r['ventas']):>8}{n(r['coste_lead'], True):>10}{n(r['coste_cita'], True):>10}"
                     f"{n(r['coste_venta'], True):>10}")
    L += ["", "Leads de la web por etiqueta UTM (solo para el reparto, no para los totales):"]
    et = leer_etiquetas(pg, "real")
    for t in TIPOS:
        for e in ETIQUETAS:
            s = [sum(f[c] for f in et if (f["tipo"], f["etiqueta"]) == (t, e)) for c in CAMPOS[:3]]
            L.append(f"  {t} {e:<13} {s[0]:>6} leads {s[1]:>5} citas {s[2]:>4} ventas")
    return "\n".join(L)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from ingesta import referencias_meta as ref
    from ingesta.db import conectar
    with conectar(autocommit=True) as pg:
        ref.actualizar(pg)         # también las de Meta: con web_etiquetada_meta_a_meta cambian las dos
        print(informe(pg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
