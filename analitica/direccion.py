"""Cálculos de la vista de Dirección y de su resumen de los lunes: parámetros de negocio por mes, ROI, coste por venta,
avisos de «Hoy hay que decidir» y previsión del mes con su probabilidad de llegar al objetivo.

Solo sumas de filas ya preparadas (panel_direccion_mes, ingesta/direccion.py) y la posterior de la previsión de Meta
(panel_prevision_modelo, analitica/prevision.py). Umbrales y valores de partida en config/direccion.yaml; los cambios
de Dirección, en direccion_parametro (con historial: cada cambio vale desde el mes en que se hace).

Fórmulas (detalle del rol técnico; los demás ven el resultado):
- ROI de un canal y tipo = (ventas del canal × margen − coste) ÷ coste, con coste = gasto en medios + citas × coste por
  cita. Ventas = negociaciones cerradas como vendidas en el periodo; citas = negociaciones abiertas en él.
- ROI total del tipo = lo mismo con las ventas, citas y medios de Meta y Google Ads, y el coste fijo en el coste.
- Coste por venta de medios = medios ÷ ventas de Meta y Google Ads; completo = (medios + citas × coste por cita + fijo) ÷
  esas ventas.
- Cada mes con el valor de sus parámetros; el mes en curso cuenta el fijo y el presupuesto en proporción a sus días.

Periodos: «mes» es el mes en curso hasta el corte (frente al mismo mes del año anterior hasta el mismo día); «3 meses»,
los 3 últimos meses cerrados; «año», de enero al último mes cerrado. Siempre frente a los mismos meses del año anterior.
"""

from __future__ import annotations

import calendar
import math
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from analitica import predictiva as pd
from ingesta import comparacion_anual as ca
from ingesta.concesionario import ErrorConfiguracion

RAIZ = Path(__file__).resolve().parent.parent
TIPOS = ("VN", "VO")
CANALES = ("meta", "google_ads")
PARAMETROS = ("objetivo_ventas", "presupuesto", "margen", "coste_cita", "coste_fijo")
RESPONSABLES = ("marketing", "ventas", "direccion")
MAXIMO_VALOR = Decimal("10000000")


# --------------------------------------------------------------------------- configuración

@dataclass(frozen=True)
class Config:
    iniciales: dict[tuple[str, str], float]            # (parámetro, tipo) → valor de partida
    gasto_base: str                                    # medios | completo
    avisos: dict
    ambar_pct: float
    simulaciones: int
    semilla: int
    intervalo: float
    meses_media: int
    tope_presupuestos: float
    maximo_lineas: int                                 # mensajes de Telegram de Dirección
    telegram: dict                                     # semáforo, avisos puntuales y /resumen


def ruta() -> Path:
    return Path(os.environ.get("CDF_DIRECCION", RAIZ / "config" / "direccion.yaml"))


def ruta_mensajes() -> Path:
    return Path(os.environ.get("CDF_MENSAJES_DIRECCION", RAIZ / "config" / "mensajes_direccion.yaml"))


@lru_cache(maxsize=4)
def _config(fichero: str) -> Config:
    cfg = yaml.safe_load(Path(fichero).read_text(encoding="utf-8")) or {}
    try:
        iniciales = {(p, t): float(cfg["parametros"][p][t]) for p in PARAMETROS for t in TIPOS}
        av, pr = cfg["avisos"], cfg["prediccion"]
        c = Config(iniciales, str(cfg.get("gasto_frente_a_presupuesto") or "medios"), av,
                   float(cfg["coste_por_venta"]["ambar_pct"]), int(pr["simulaciones"]), int(pr["semilla"]),
                   float(pr["intervalo"]), int(pr["meses_media"]), float(pr["tope_presupuestos"]),
                   int(cfg["telegram"]["maximo_lineas"]), cfg["telegram"])
        sem = c.telegram["semaforo"]
        float(sem["ventas_verde_desde"]), float(sem["roi_verde_desde_pct"]), float(sem["mes_ambar_desde_pct"])
        int(c.telegram["avisos_puntuales"]["maximo_al_dia"])
        int(c.telegram["cierre"]["ventas_minimas_para_juzgar"]), float(c.telegram["cierre"]["gasto_relevante"])
        bool(c.telegram["comando_resumen"]["activo"])
        for k in ("gasto", "ventas", "canal", "gads_sin_citas", "stock_vo"):
            if av[k]["responsable"] not in RESPONSABLES:
                raise ValueError
        for v in (av.get("motor") or {}).values():
            if v["responsable"] not in RESPONSABLES:
                raise ValueError
            int(v["prioridad"])
    except (KeyError, TypeError, ValueError):
        raise ErrorConfiguracion("config/direccion.yaml: faltan parámetros, avisos, coste_por_venta, prediccion o "
                                 "telegram, o un responsable no es marketing, ventas ni direccion") from None
    if c.gasto_base not in ("medios", "completo") or any(v < 0 for v in iniciales.values()):
        raise ErrorConfiguracion("config/direccion.yaml: gasto_frente_a_presupuesto es medios o completo, y los "
                                 "parámetros son números ≥ 0")
    return c


def config() -> Config:
    return _config(str(ruta()))


@lru_cache(maxsize=4)
def _mensajes(fichero: str) -> dict:
    return yaml.safe_load(Path(fichero).read_text(encoding="utf-8")) or {}


def mensajes() -> dict:
    return _mensajes(str(ruta_mensajes()))


def texto(clave: str, **valores) -> str:
    """Un texto de config/mensajes_direccion.yaml («avisos.gasto»), con sus huecos rellenos."""
    t = mensajes()
    for parte in clave.split("."):
        t = t[parte]
    return str(t).format(**valores).strip()


# --------------------------------------------------------------------------- parámetros con historial

def primero_de_mes(d: date) -> date:
    return d.replace(day=1)


def fin_de_mes(m: date) -> date:
    return m.replace(day=calendar.monthrange(m.year, m.month)[1])


def mes_siguiente(m: date) -> date:
    return fin_de_mes(m) + timedelta(days=1)


def mes_anterior(m: date, n: int = 1) -> date:
    for _ in range(n):
        m = primero_de_mes(m - timedelta(days=1))
    return m


@dataclass
class Parametros:
    iniciales: dict[tuple[str, str], float]
    cambios: list[dict] = field(default_factory=list)     # tipo, parametro, valor, desde, usuario, cambiado_at

    def valor(self, parametro: str, tipo: str, mes: date) -> float:
        """El valor que tenía en ese mes: el último cambio que vale desde ese mes o antes; sin cambios, el de partida."""
        mes = primero_de_mes(mes)
        validos = [c for c in self.cambios if c["tipo"] == tipo and c["parametro"] == parametro and c["desde"] <= mes]
        if not validos:
            return self.iniciales[(parametro, tipo)]
        return float(max(validos, key=lambda c: (c["desde"], c["cambiado_at"], c.get("id", 0)))["valor"])

    def historial(self, n: int = 10) -> list[dict]:
        return sorted(self.cambios, key=lambda c: (c["cambiado_at"], c.get("id", 0)), reverse=True)[:n]


def leer_parametros(pg, cfg: Config | None = None) -> Parametros:
    cfg = cfg or config()
    cambios = [dict(zip(("id", "tipo", "parametro", "valor", "desde", "usuario", "cambiado_at"), f)) for f in pg.execute(
        "SELECT id, tipo, parametro, valor, desde, usuario, cambiado_at FROM direccion_parametro ORDER BY id")]
    return Parametros(cfg.iniciales, cambios)


def leer_valor(texto_valor: str) -> Decimal | None:
    """Un número ≥ 0 escrito a mano («5.000», «1234,50», «15 €»); None si no lo es."""
    t = re.sub(r"[\s€]", "", str(texto_valor or ""))
    if not t or len(t) > 20:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        return None
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None
    return v if Decimal(0) <= v <= MAXIMO_VALOR else None


def guardar_parametros(pg, valores: dict[tuple[str, str], Decimal], usuario: str, hoy: date,
                       actuales: Parametros) -> list[tuple[str, str]]:
    """Anota los que cambian respecto a su valor de este mes, válidos desde este mes. Devuelve los cambiados."""
    mes = primero_de_mes(hoy)
    cambiados = [(p, t) for (p, t), v in valores.items() if float(v) != actuales.valor(p, t, mes)]
    with pg.transaction():
        for p, t in cambiados:
            pg.execute("INSERT INTO direccion_parametro (tipo, parametro, valor, desde, usuario) VALUES (%s, %s, %s, %s, %s)",
                       (t, p, valores[(p, t)], mes, usuario))
    return cambiados


# --------------------------------------------------------------------------- periodos y sumas

@dataclass(frozen=True)
class Periodo:
    clave: str                     # mes | tres_meses | anio
    meses: tuple[date, ...]        # meses del periodo (filas «mes»)
    anteriores: tuple[date, ...]   # los mismos del año anterior
    parcial: bool                  # el mes en curso: el anterior es la fila «hasta_dia»
    hasta: date | None             # último día (mes en curso: el corte)


def periodos(corte: date) -> dict[str, Periodo]:
    actual = primero_de_mes(corte)
    cerrados = []
    m = mes_anterior(actual)
    while len(cerrados) < 3:
        cerrados.insert(0, m)
        m = mes_anterior(m)
    del_anio = []
    m = date(actual.year, 1, 1)
    while m < actual:
        del_anio.append(m)
        m = mes_siguiente(m)
    atras = lambda ms: tuple(x.replace(year=x.year - 1) for x in ms)  # noqa: E731
    return {"mes": Periodo("mes", (actual,), (actual.replace(year=actual.year - 1),), True, corte),
            "tres_meses": Periodo("tres_meses", tuple(cerrados), atras(cerrados), False, fin_de_mes(cerrados[-1])),
            "anio": Periodo("anio", tuple(del_anio), atras(del_anio), False,
                            fin_de_mes(del_anio[-1]) if del_anio else None)}


class Meses:
    """Las filas de panel_direccion_mes por (mes, periodo, canal, tipo)."""

    def __init__(self, corte: date, filas: list[dict]):
        self.corte = corte
        self.de = {(f["mes"], f["periodo"], f["canal"], f["tipo"]): f for f in filas}

    def fila(self, mes: date, anterior_parcial: bool, canal: str, tipo: str) -> dict | None:
        return self.de.get((mes, "hasta_dia" if anterior_parcial else "mes", canal, tipo))

    def fraccion(self, mes: date, anterior_parcial: bool) -> float:
        """Parte del mes que cuenta (fijo y presupuesto): el mes en curso, hasta el corte."""
        f = next((x for x in self.de.values() if x["mes"] == mes
                  and x["periodo"] == ("hasta_dia" if anterior_parcial else "mes")), None)
        hasta = f["hasta"] if f else fin_de_mes(mes)
        return min(1.0, hasta.day / fin_de_mes(mes).day) if hasta < fin_de_mes(mes) else 1.0


@dataclass
class Suma:
    gasto: float | None = None     # euros de medios
    citas: int | None = None
    ventas: int | None = None
    leads: int | None = None
    ingreso: float = 0.0           # ventas × margen de su mes
    coste_citas: float = 0.0       # citas × coste por cita de su mes
    fijo: float = 0.0              # coste fijo (en proporción en el mes en curso)
    presupuesto: float = 0.0
    objetivo: float = 0.0
    meses: int = 0
    meses_con_datos: int = 0

    @property
    def coste(self) -> float | None:
        return None if self.gasto is None else self.gasto + self.coste_citas

    def roi(self, con_fijo: bool = False) -> float | None:
        c = self.coste
        if c is None or self.ventas is None:
            return None
        c += self.fijo if con_fijo else 0
        return (self.ingreso - c) / c if c > 0 else None


def _mas(a, b):
    return b if a is None else (a if b is None else a + b)


def sumar(ms: Meses, par: Parametros, meses: tuple[date, ...], parcial: bool, tipo: str,
          canales: tuple[str, ...]) -> Suma:
    """Suma de los canales pedidos en esos meses, con los parámetros de cada mes."""
    s = Suma()
    for m in meses:
        fr = ms.fraccion(m, parcial)
        s.meses += 1
        s.fijo += par.valor("coste_fijo", tipo, m) * fr
        s.presupuesto += par.valor("presupuesto", tipo, m) * fr
        s.objetivo += par.valor("objetivo_ventas", tipo, m)            # el del mes entero, también en curso
        hay = False
        for c in canales:
            f = ms.fila(m, parcial, c, tipo)
            if f is None:
                continue
            if f["gasto_cents"] is not None:
                s.gasto = _mas(s.gasto, f["gasto_cents"] / 100)
            for k, n in (("citas", f["negociaciones"]), ("ventas", f["ventas"]), ("leads", f["leads"])):
                if n is not None:
                    setattr(s, k, _mas(getattr(s, k), n))
                    hay = True
            s.ingreso += (f["ventas"] or 0) * par.valor("margen", tipo, m)
            s.coste_citas += (f["negociaciones"] or 0) * par.valor("coste_cita", tipo, m)
        s.meses_con_datos += hay
    return s


def gasto_para_presupuesto(s: Suma, base: str) -> float | None:
    if s.gasto is None:
        return None
    return s.gasto + (s.coste_citas + s.fijo if base == "completo" else 0)


# --------------------------------------------------------------------------- estadísticas

@dataclass
class Cifras:
    """Lo de un tipo en un periodo: por canal y en total."""
    canal: dict[str, Suma]          # meta, google_ads
    pagado: Suma                    # Meta + Google Ads
    todas: Suma                     # todos los canales (ventas totales frente al objetivo)

    @property
    def coste_venta_medios(self) -> float | None:
        p = self.pagado
        return p.gasto / p.ventas if p.gasto is not None and p.ventas else None

    @property
    def coste_venta_completo(self) -> float | None:
        p = self.pagado
        return (p.gasto + p.coste_citas + p.fijo) / p.ventas if p.gasto is not None and p.ventas else None

    @property
    def coste_cita(self) -> float | None:
        p = self.pagado
        return p.gasto / p.citas if p.gasto is not None and p.citas else None


def cifras(ms: Meses, par: Parametros, meses: tuple[date, ...], parcial: bool, tipo: str) -> Cifras:
    return Cifras({c: sumar(ms, par, meses, parcial, tipo, (c,)) for c in CANALES},
                  sumar(ms, par, meses, parcial, tipo, CANALES),
                  sumar(ms, par, meses, parcial, tipo, ("meta", "google_ads", "otros")))


def margen_medio(par: Parametros, tipo: str, meses: tuple[date, ...]) -> float | None:
    return sum(par.valor("margen", tipo, m) for m in meses) / len(meses) if meses else None


def color_coste(coste: float | None, margen: float | None, cfg: Config) -> str:
    """verde, ambar o rojo: el coste completo por venta frente al margen por venta."""
    if coste is None or not margen:
        return "sin_datos"
    if coste > margen:
        return "rojo"
    return "ambar" if coste >= margen * cfg.ambar_pct / 100 else "verde"


# --------------------------------------------------------------------------- previsión del mes

@dataclass
class Prevision:
    tipo: str
    mes: date
    objetivo: float
    leads: tuple[int, int, int]
    citas: tuple[int, int, int]
    ventas: tuple[int, int, int]
    probabilidad: float
    ya: dict                        # leads, citas y ventas ya cerradas en el mes
    metodo_meta: str                # modelo (Meta con su previsión) | media | sin_datos
    faltan: int
    extra: float | None             # euros de más para llegar (None: no hace falta o no se sabe)
    extra_tope: bool
    canal_extra: str | None
    coste_venta_extra: float | None
    semanas: int


def semanas_que_faltan(mes: date, corte: date) -> list[tuple[date, float]]:
    """(semana, parte que falta) de las semanas que tocan el mes: los días de la semana que son del mes y posteriores
    al corte, entre 7 (las ventas del mes se cuentan por su fecha real, no por la semana)."""
    salida = []
    fin = fin_de_mes(mes)
    s = mes - timedelta(days=mes.weekday())
    while s <= fin:
        desde, hasta = max(s, mes, corte + timedelta(days=1)), min(s + timedelta(days=6), fin)
        if hasta >= desde:
            salida.append((s, ((hasta - desde).days + 1) / 7))
        s += timedelta(days=7)
    return salida


def tasas(ms: Meses, tipo: str, canal: str, meses: tuple[date, ...]) -> dict[str, float] | None:
    """Leads, citas y ventas por semana de un canal en esos meses (media); None sin datos."""
    tot = {"leads": 0, "negociaciones": 0, "ventas": 0}
    semanas = 0
    for m in meses:
        f = ms.fila(m, False, canal, tipo)
        if f is None or not f["semanas_negociaciones"]:
            continue
        semanas += f["semanas"]
        for k in tot:
            tot[k] += f[k] or 0
    return {k: v / semanas for k, v in tot.items()} if semanas else None


def _cuantiles(x: np.ndarray, intervalo: float) -> tuple[int, int, int]:
    lo = (1 - intervalo) / 2
    q = np.quantile(x, [lo, 0.5, 1 - lo])
    return int(math.floor(q[0])), int(round(q[1])), int(math.ceil(q[2]))


def _semilla(base: int, tipo: str, mes: date) -> int:
    return base * 1_000_003 + (1 if tipo == "VN" else 2) * 10_007 + mes.year * 13 + mes.month


def prever(ms: Meses, par: Parametros, tipo: str, mes: date, posterior: dict | None, cfg: Config,
           mejor: tuple[str, float] | None) -> Prevision:
    """Previsión de leads, citas y ventas del mes (lo ya cerrado más lo que falta) y su probabilidad de llegar al
    objetivo. `posterior`: la de Meta del tipo (panel_prevision_modelo), si está validada. `mejor`: (canal, coste por
    venta) del canal más rentable de los 3 últimos meses cerrados."""
    rng = np.random.default_rng(_semilla(cfg.semilla, tipo, mes))
    sims = cfg.simulaciones
    faltan_s = semanas_que_faltan(mes, ms.corte)
    pesos = np.array([w for _, w in faltan_s], float)
    ya = {"leads": 0, "citas": 0, "ventas": 0}
    if primero_de_mes(ms.corte) == mes:
        for c in ("meta", "google_ads", "otros"):
            f = ms.fila(mes, False, c, tipo)
            if f:
                ya["leads"] += f["leads"] or 0
                ya["citas"] += f["negociaciones"] or 0
                ya["ventas"] += f["ventas"] or 0
    total = {k: np.full(sims, v, dtype=np.int64) for k, v in ya.items()}
    cerrados = periodos(ms.corte)["tres_meses"].meses[-cfg.meses_media:]
    metodo = "sin_datos"
    for canal in ("meta", "google_ads", "otros"):
        if not faltan_s:
            break
        if canal == "meta" and posterior is not None:
            semanas = [s for s, _ in faltan_s]
            sim = pd.simular(pd.Posterior(tuple(posterior["columnas"]), tuple(posterior["media"]),
                                          tuple(map(tuple, posterior["covarianza"])), posterior["a"], posterior["b"],
                                          (posterior["cita_a"], posterior["cita_b"]),
                                          (posterior["venta_a"], posterior["venta_b"]), posterior["trends"]),
                             semanas, [posterior["gasto_semanal_cents"] / 100] * len(semanas),
                             posterior["regimen_desde"], sims, _semilla(cfg.semilla, tipo, mes))
            for k, arr in (("leads", sim.leads), ("citas", sim.citas), ("ventas", sim.ventas)):
                total[k] += rng.binomial(arr, pesos[None, :]).sum(axis=1)   # la parte de la semana que falta
            metodo = "modelo"
            continue
        t = tasas(ms, tipo, canal, cerrados)
        if t is None:
            continue
        if metodo == "sin_datos":
            metodo = "media"
        for k, col in (("leads", "leads"), ("citas", "negociaciones"), ("ventas", "ventas")):
            total[k] += rng.poisson(t[col] * pesos.sum(), sims)
    objetivo = par.valor("objetivo_ventas", tipo, mes)
    ventas = _cuantiles(total["ventas"], cfg.intervalo)
    prob = float(np.mean(total["ventas"] >= objetivo))
    faltan = max(0, math.ceil(objetivo - ventas[1]))
    extra, tope, canal_x, cpv = None, False, None, None
    if faltan and mejor:
        canal_x, cpv = mejor
        extra = faltan * cpv
        limite = par.valor("presupuesto", tipo, mes) * (cfg.tope_presupuestos - 1)
        if extra > limite:
            extra, tope = limite, True
    return Prevision(tipo, mes, objetivo, _cuantiles(total["leads"], cfg.intervalo),
                     _cuantiles(total["citas"], cfg.intervalo), ventas, prob, ya, metodo, faltan, extra, tope, canal_x,
                     cpv, len(faltan_s))


def mejor_canal(ms: Meses, par: Parametros, tipo: str, meses: tuple[date, ...] | None = None,
                fuera: frozenset[str] = frozenset()) -> tuple[str, float] | None:
    """(canal, coste por venta con citas) del canal con mejor ROI en los 3 últimos meses cerrados (o en `meses`), sin
    los de `fuera`."""
    meses = meses or periodos(ms.corte)["tres_meses"].meses
    candidatos = []
    for c in CANALES:
        if c in fuera:
            continue
        s = sumar(ms, par, meses, False, tipo, (c,))
        r = s.roi()
        if r is not None and s.ventas:
            candidatos.append((r, c, s.coste / s.ventas))
    if not candidatos:
        return None
    _, c, cpv = max(candidatos)
    return c, cpv


# --------------------------------------------------------------------------- avisos de «Hoy hay que decidir»

@dataclass
class Aviso:
    clave: str
    tipo: str | None
    texto: str
    que_hacer: str
    responsable: str
    impacto: float | None           # euros en juego; None: sin euros (avisos del motor)
    prioridad: int = 0
    enlace: str | None = None
    # Qué indicador de «Hoy hay que decidir» está en rojo («gasto:VN», «canal:meta:VO»…; los del motor, None) y sus
    # cifras, para escribirlo en otros sitios (mensajes de Telegram, alertas/mensajes_direccion.py)
    indicador: str | None = None
    datos: dict = field(default_factory=dict)

    def orden(self) -> tuple:
        return (self.impacto is None, -(self.impacto or 0), self.prioridad)


def avisos(ms: Meses, par: Parametros, cfg: Config, previsiones: dict[str, Prevision],
           motor: list[dict], stock_vo: dict | None, nombres_tipo: dict[str, str]) -> list[Aviso]:
    """Todos los avisos, de más a menos euros en juego (los sin euros, detrás por prioridad). El panel enseña los
    `cfg.avisos['maximo']` primeros."""
    av = cfg.avisos
    per = periodos(ms.corte)
    salida: list[Aviso] = []
    nombre_canal = {"meta": texto("canales.meta"), "google_ads": texto("canales.google_ads")}
    for t in TIPOS:
        tt = nombres_tipo[t]
        anio = per["anio"]
        # ---- gasto del año frente al presupuesto acumulado
        if anio.meses:
            s = sumar(ms, par, anio.meses, False, t, CANALES)
            g = gasto_para_presupuesto(s, cfg.gasto_base)
            if g is not None and s.presupuesto > 0 and g > s.presupuesto * (1 + av["gasto"]["por_encima_pct"] / 100):
                salida.append(Aviso("gasto", t, texto("avisos.gasto", tipo=tt, pct=_pct(g / s.presupuesto - 1),
                                                      gasto=_euros(g), presupuesto=_euros(s.presupuesto),
                                                      meses=_meses_texto(anio.meses)),
                                    texto("avisos.gasto_que_hacer"), av["gasto"]["responsable"], g - s.presupuesto,
                                    enlace=f"/marketing?tipo={t}&pestana=meta", indicador=f"gasto:{t}",
                                    datos={"gasto": g, "presupuesto": s.presupuesto, "meses": anio.meses}))
        # ---- ventas frente al objetivo
        margen = par.valor("margen", t, primero_de_mes(ms.corte))
        prev = previsiones.get(t)
        partes, impacto, datos = [], 0.0, {}
        if prev and prev.probabilidad < av["ventas"]["probabilidad_minima"]:
            partes.append(texto("avisos.ventas_mes", prob=_pct(prev.probabilidad), objetivo=_n(prev.objetivo),
                                previstas=_n(prev.ventas[1])))
            impacto = max(impacto, max(0.0, prev.objetivo - prev.ventas[1]) * margen)
            datos.update(probabilidad=prev.probabilidad, objetivo=prev.objetivo, previstas=prev.ventas[1], mes=prev.mes)
        tres = per["tres_meses"]
        s3 = sumar(ms, par, tres.meses, False, t, ("meta", "google_ads", "otros"))
        if s3.ventas is not None and s3.objetivo and s3.ventas < s3.objetivo * av["ventas"]["tres_meses_minimo_pct"] / 100:
            sa = sumar(ms, par, anio.meses, False, t, ("meta", "google_ads", "otros")) if anio.meses else None
            partes.append(texto("avisos.ventas_tres_meses", ventas=_n(s3.ventas), objetivo=_n(s3.objetivo),
                                ventas_anio=_n(sa.ventas if sa else None), objetivo_anio=_n(sa.objetivo if sa else None)))
            impacto = max(impacto, (s3.objetivo - s3.ventas) * margen)
            datos.update(ventas_tres=s3.ventas, objetivo_tres=s3.objetivo)
        if partes:
            salida.append(Aviso("ventas", t, f"{tt}: " + " ".join(partes), texto("avisos.ventas_que_hacer"),
                                av["ventas"]["responsable"], impacto, enlace=f"/ventas?tipo={t}",
                                indicador=f"ventas:{t}", datos=datos))
        # ---- canales poco rentables (3 últimos meses cerrados)
        for c in CANALES:
            s = sumar(ms, par, tres.meses, False, t, (c,))
            r = s.roi()
            if r is None or (s.gasto or 0) < av["canal"]["minimo_gasto"]:
                continue
            clave = ("parar" if r * 100 < av["canal"]["parar_por_debajo_pct"]
                     else "revisar" if r * 100 < av["canal"]["revisar_por_debajo_pct"] else None)
            if clave:
                beneficio = s.ingreso - s.coste
                salida.append(Aviso(f"canal_{clave}", t, texto(f"avisos.canal_{clave}", canal=nombre_canal[c], tipo=tt,
                                                               roi=_pct(r), gasto=_euros(s.coste),
                                                               ventas=_n(s.ventas)),
                                    texto(f"avisos.canal_{clave}_que_hacer"), av["canal"]["responsable"],
                                    max(0.0, s.coste * av["canal"]["revisar_por_debajo_pct"] / 100 - beneficio),
                                    enlace=f"/marketing?tipo={t}&pestana={c}", indicador=f"canal:{c}:{t}",
                                    datos={"canal": c, "roi": r, "ventas": s.ventas, "coste": s.coste}))
        # ---- Google Ads sin citas el último mes cerrado
        ultimo = tres.meses[-1]
        f = ms.fila(ultimo, False, "google_ads", t)
        if f and f["gasto_cents"] and f["negociaciones"] == 0 and f["semanas_negociaciones"]:
            salida.append(Aviso("gads_sin_citas", t, texto("avisos.gads_sin_citas", tipo=tt, mes=_mes_texto(ultimo),
                                                           gasto=_euros(f["gasto_cents"] / 100)),
                                texto("avisos.gads_sin_citas_que_hacer"), av["gads_sin_citas"]["responsable"],
                                f["gasto_cents"] / 100, enlace=f"/marketing?tipo={t}&pestana=google_ads",
                                indicador=f"gads_sin_citas:{t}", datos={"mes": ultimo, "gasto": f["gasto_cents"] / 100}))
    # ---- stock de VO que lleva demasiado
    if stock_vo and stock_vo["n"] >= av["stock_vo"]["minimo"]:
        salida.append(Aviso("stock_vo", "VO", texto("avisos.stock_vo", n=_n(stock_vo["n"]), maximo=_n(stock_vo["maximo"]),
                                                    fecha=stock_vo["fecha"]),
                            texto("avisos.stock_vo_que_hacer"), av["stock_vo"]["responsable"], None,
                            int(av["stock_vo"]["prioridad"]), enlace="/ventas?tipo=VO&riesgo=1", indicador="stock_vo:VO",
                            datos={"n": stock_vo["n"], "maximo": stock_vo["maximo"], "fecha": stock_vo["fecha"],
                                   "dias": int(av["stock_vo"]["dias"])}))
    # ---- avisos del motor de alertas, uno por regla
    reglas = av.get("motor") or {}
    por_regla: dict[str, list[dict]] = defaultdict(list)
    for a in motor:
        if a["regla"] in reglas:
            por_regla[a["regla"]].append(a)
    for regla, lista in por_regla.items():
        extra = texto("avisos.motor_mas", n=len(lista) - 1) if len(lista) > 1 else ""
        tipos = {a["tipo"] for a in lista}
        salida.append(Aviso(f"motor_{regla}", tipos.pop() if len(tipos) == 1 else None, f"{lista[0]['texto']}{extra}",
                            texto(f"avisos.motor_que_hacer.{reglas[regla]['responsable']}"),
                            reglas[regla]["responsable"], None, int(reglas[regla]["prioridad"])))
    return sorted(salida, key=Aviso.orden)


def indicadores() -> list[str]:
    """Todos los indicadores propios de «Hoy hay que decidir» (los del motor de alertas, no: avisan por su cuenta)."""
    salida = []
    for t in TIPOS:
        salida += [f"gasto:{t}", f"ventas:{t}"] + [f"canal:{c}:{t}" for c in CANALES] + [f"gads_sin_citas:{t}"]
    return salida + ["stock_vo:VO"]


def stock_vo_viejo(pg, origen: str | None, dias: int) -> dict | None:
    """Coches de VO con más de `dias` días (en stock del CRM o, sin él, publicados), del último precálculo."""
    if origen is None:
        return None
    dia = pg.execute("SELECT max(dia) FROM panel_precio_vo WHERE origen = %s", (origen,)).fetchone()[0]
    if dia is None:
        return None
    n, maximo = pg.execute("""SELECT count(*) FILTER (WHERE coalesce(dias_stock, dias_publicado) > %s),
                                     max(coalesce(dias_stock, dias_publicado))
                              FROM panel_precio_vo WHERE origen = %s AND dia = %s""", (dias, origen, dia)).fetchone()
    return {"n": int(n), "maximo": maximo, "fecha": f"{dia:%d-%m}", "dia": dia}


def alertas_motor(pg) -> list[dict]:
    """Las alertas reales abiertas del último día evaluado (las del motor de las 09:15)."""
    dia = pg.execute("SELECT max(fecha) FROM alertas WHERE origen = 'real'").fetchone()[0]
    if dia is None:
        return []
    vistas, salida = set(), []
    for regla, clave, tipo, txt in pg.execute(
            """SELECT regla, clave, tipo, texto FROM alertas WHERE origen = 'real' AND fecha = %s
               AND estado IN ('nueva', 'abierta') ORDER BY regla, clave, rol""", (dia,)):
        if (regla, clave) not in vistas:           # la misma alerta para varios roles, una vez
            vistas.add((regla, clave))
            salida.append({"regla": regla, "clave": clave, "tipo": tipo, "texto": txt})
    return salida


def posterior_meta(pg, tipo: str) -> dict | None:
    """La posterior validada de Meta del tipo (último cálculo real), o None."""
    cols = ("columnas", "media", "covarianza", "a", "b", "cita_a", "cita_b", "venta_a", "venta_b", "trends",
            "gasto_semanal_cents", "regimen_desde", "validada")
    f = pg.execute(f"""SELECT {', '.join(cols)} FROM panel_prevision_modelo WHERE origen = 'real' AND modelo IS NULL
                       AND tipo = %s AND dia = (SELECT max(dia) FROM panel_prevision_modelo WHERE origen = 'real')""",
                   (tipo,)).fetchone()
    if f is None:
        return None
    v = dict(zip(cols, f))
    return v if v["validada"] else None


# --------------------------------------------------------------------------- formato común

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")


def _n(x) -> str:
    if x is None:
        return "—"
    return f"{round(x):,}".replace(",", ".").replace("-", "−")


def _euros(x: float | None) -> str:
    return "—" if x is None else f"{_n(x)} €"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{round(x * 100):,} %".replace(",", ".").replace("-", "−")


def _mes_texto(m: date) -> str:
    return MESES[m.month - 1]


def _meses_texto(meses: tuple[date, ...]) -> str:
    if not meses:
        return ""
    if len(meses) == 1:
        return f"{MESES[meses[0].month - 1]}"
    return f"{MESES[meses[0].month - 1]}–{MESES[meses[-1].month - 1]}"
