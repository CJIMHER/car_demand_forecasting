"""Modelo a modelo (panel_modelo, ingesta/modelos.py): «Candidatos para las próximas campañas» de Marketing (subpestaña
Tendencia) y «Modelo a modelo» de Ventas, y la calidad del clic de Google Ads (panel_gads_campana).

Las señales de los candidatos (verde, ámbar o rojo) salen de los umbrales de config/candidatos.yaml y sus frases de
config/mensajes_marketing.yaml: marketing ve la frase, nunca el umbral. Lo que no tiene datos sale «—» con el motivo.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import yaml

from ingesta import modelos as im
from ingesta.campanas import RAIZ
from ingesta.concesionario import Concesionario, ErrorConfiguracion
from panel import formato as fmt
from panel import mensajes as msj
from panel import negocio as ng
from panel import precio as pr

VERDE, AMBAR, ROJO, SIN = "verde", "ambar", "rojo", "sin_datos"
COLORES = {VERDE: "Verde", AMBAR: "Ámbar", ROJO: "Rojo", SIN: "Sin datos"}
FUENTE_TIPO = {"VN": "vn", "VO": "vo"}            # la fuente de la web de la marca de cada tipo (fuentes_en_pausa)


@dataclass(frozen=True)
class Umbrales:
    verde_meses: float
    ambar_meses: float
    verde_max_pct: float
    ambar_max_pct: float
    baja_pct: float
    sube_pct: float
    demanda_pct: float
    demanda_minimo: int


def ruta() -> Path:
    return Path(os.environ.get("CDF_CANDIDATOS", RAIZ / "config" / "candidatos.yaml"))


@lru_cache(maxsize=4)
def _umbrales(fichero: str) -> Umbrales:
    cfg = yaml.safe_load(Path(fichero).read_text(encoding="utf-8")) or {}
    c, v = cfg.get("candidatos") or {}, cfg.get("ventas_modelo") or {}
    try:
        u = Umbrales(float(c["stock"]["verde_meses"]), float(c["stock"]["ambar_meses"]),
                     float(c["precio"]["verde_max_pct"]), float(c["precio"]["ambar_max_pct"]),
                     float(c["tendencia"]["baja_pct"]), float(c["tendencia"]["sube_pct"]),
                     float(v["tendencia_pct"]), int(v["minimo"]))
    except (KeyError, TypeError, ValueError):
        raise ErrorConfiguracion("config/candidatos.yaml: faltan umbrales (candidatos.stock, precio y tendencia; "
                                 "ventas_modelo)") from None
    if u.ambar_meses > u.verde_meses or u.verde_max_pct > u.ambar_max_pct:
        raise ErrorConfiguracion("config/candidatos.yaml: el ámbar va entre el verde y el rojo")
    return u


def umbrales() -> Umbrales:
    return _umbrales(str(ruta()))


def textos() -> dict:
    return msj.config().get("candidatos") or {}


# --------------------------------------------------------------------------- señales

def cobertura(f: dict) -> float | None:
    """Meses de venta que cubre nuestro stock (None sin datos; inf sin ventas)."""
    if f["stock_propio"] is None or f["ventas_6m"] is None:
        return None
    if not f["ventas_6m"]:
        return float("inf") if f["stock_propio"] else 0.0
    return f["stock_propio"] / (f["ventas_6m"] / 6)


def senal_stock(f: dict, u: Umbrales) -> tuple[str, str]:
    t = textos().get("stock") or {}
    c = cobertura(f)
    if c is None:
        return SIN, t.get("sin_datos", "")
    unidades = fmt.miles(f["stock_propio"])
    if not f["stock_propio"]:
        return ROJO, t.get("sin_stock", "")
    if c == float("inf"):
        return VERDE, t.get("sin_ventas", "").format(unidades=unidades)
    color = VERDE if c > u.verde_meses else AMBAR if c > u.ambar_meses else ROJO
    return color, t.get(color, "").format(unidades=unidades, meses=fmt.decimal(c, 1))


def precio_pct(f: dict) -> float | None:
    if not f["precio_propio_cents"] or not f["precio_mercado_cents"]:
        return None
    return round((f["precio_propio_cents"] / f["precio_mercado_cents"] - 1) * 100, 6)     # sin restos de coma flotante


def senal_precio(f: dict, u: Umbrales) -> tuple[str, str]:
    t = textos().get("precio") or {}
    p = precio_pct(f)
    if p is None:
        return SIN, t.get("sin_datos", "")
    color = VERDE if p <= u.verde_max_pct else AMBAR if p <= u.ambar_max_pct else ROJO
    return color, t.get(color, "")


def tendencia_pct(f: dict) -> float | None:
    if f["atencion_4s"] is None or f["atencion_12s"] is None:
        return None
    base, rec = float(f["atencion_12s"]), float(f["atencion_4s"])
    return 0.0 if not base and not rec else float("inf") if not base else round((rec / base - 1) * 100, 6)


def senal_tendencia(f: dict, u: Umbrales) -> tuple[str, str]:
    t = textos().get("tendencia") or {}
    p = tendencia_pct(f)
    if p is None:
        return SIN, t.get("sin_datos", "")
    color = ROJO if p < -u.baja_pct else VERDE if p > u.sube_pct else AMBAR
    return color, t.get(color, "")


def recomendado(f: dict, u: Umbrales) -> bool:
    """Más de verde_meses de cobertura, precio como mucho verde_max_pct por encima y búsquedas que no bajan."""
    c, p, s = cobertura(f), precio_pct(f), senal_tendencia(f, u)[0]
    return c is not None and c > u.verde_meses and p is not None and p <= u.verde_max_pct and s in (VERDE, AMBAR)


def _datos_del(dia_mercado: date | None, tipos: tuple[str, ...], conc: Concesionario) -> str:
    """Con qué fecha van el stock y los precios, y si la web de la marca está en pausa (sin el motivo)."""
    if dia_mercado is None:
        return ""
    t = textos()
    pausas = [p for p in (conc.pausa(FUENTE_TIPO[x]) for x in tipos) if p]
    if pausas:
        return t.get("en_pausa", "").format(dia=fmt.fecha(dia_mercado), pausa=fmt.fecha(min(p.desde for p in pausas)))
    return t.get("datos_del", "").format(dia=fmt.fecha(dia_mercado))


def candidatos(pg, origen: str | None, tipo: str, conc: Concesionario) -> dict:
    dia, filas = im.leer(pg, origen)
    tipos = ("VN", "VO") if tipo == "todo" else (tipo,)
    if not filas:
        return ng.bloque(origen, hay=False)
    u, t = umbrales(), textos()
    grupos = []
    for tp in tipos:
        lista = []
        for f in (x for x in filas if x["tipo"] == tp):
            if f["stock_propio"] is None and f["atencion_4s"] is None:
                continue                         # ni stock ni búsquedas: no es un candidato del que se pueda hablar
            senales = [{"clave": k, "nombre": n, "color": c, "color_texto": COLORES[c], "motivo": m}
                       for k, n, (c, m) in (("stock", "Stock", senal_stock(f, u)),
                                            ("precio", "Precio frente a la competencia", senal_precio(f, u)),
                                            ("tendencia", "Tendencia", senal_tendencia(f, u)))]
            rec = recomendado(f, u)
            c = cobertura(f)
            lista.append({"modelo": f["modelo"], "tipo": tp, "recomendado": rec,
                          "veredicto": t.get("recomendado" if rec else "no_recomendado", ""), "senales": senales,
                          "_orden": (not rec, -(c if c is not None else -1), f["modelo"])})
        lista.sort(key=lambda x: x.pop("_orden"))
        grupos.append({"tipo": tp, "nombre": ng.TIPOS[tp], "modelos": lista})
    dia_m = max((f["mercado_dia"] for f in filas if f["mercado_dia"] and f["tipo"] in tipos), default=None)
    trends = max((f["trends_dia"] for f in filas if f["trends_dia"]), default=None)
    return ng.bloque(origen, grupos=grupos, datos_del=_datos_del(dia_m, tipos, conc),
                     trends=fmt.fecha(trends) if trends else None, hay=any(g["modelos"] for g in grupos))


# --------------------------------------------------------------------------- Ventas: modelo a modelo

def _n(x) -> str:
    return fmt.GUION if x is None else fmt.miles(x)


def demanda_tendencia(f: dict, u: Umbrales) -> str:
    a, b = f["negociaciones_4s"], f["negociaciones_4s_ant"]
    if a is None or b is None:
        return fmt.GUION
    if max(a, b) < u.demanda_minimo:
        return "pocos datos"
    cambio = (a / b - 1) * 100 if b else float("inf")
    return "sube" if cambio > u.demanda_pct else "baja" if cambio < -u.demanda_pct else "estable"


def ventas(pg, origen: str | None, tipo: str, conc: Concesionario, precio: dict | None = None,
           modelo_vo: str | None = None) -> dict:
    """`precio`: el bloque «Precio de nuestros VO» (los mismos coches, uno a uno, al pulsar un modelo de VO)."""
    dia, filas = im.leer(pg, origen)
    if not filas:
        return ng.bloque(origen, hay=False)
    u = umbrales()
    tipos = ("VN", "VO") if tipo == "todo" else (tipo,)
    precio = precio or {}
    grupos = []
    for tp in tipos:
        lista = []
        for f in (x for x in filas if x["tipo"] == tp):
            p = precio_pct(f)
            fila = {"modelo": f["modelo"], "stock": _n(f["stock_propio"]), "mercado": _n(f["stock_mercado"]),
                    "precio": fmt.euros(f["precio_propio_cents"]), "precio_mercado": fmt.euros(f["precio_mercado_cents"]),
                    "frente": fmt.GUION if p is None else fmt.porcentaje(p, 0, signo=True),
                    "leads": f"{_n(f['leads_4s'])} / {_n(f['leads_anio'])}",
                    "negociaciones": f"{_n(f['negociaciones_4s'])} / {_n(f['negociaciones_anio'])}",
                    "ventas": f"{_n(f['ventas_4s'])} / {_n(f['ventas_anio'])}", "tendencia": demanda_tendencia(f, u)}
            if tp == "VO":
                fila["url"] = f"/ventas?tipo={tipo}&{pr.PARAMETRO}={quote(f['modelo'], safe='')}#t-modelos"
                fila["abierto"] = modelo_vo == f["modelo"]
                # Nuestros coches de ese modelo, uno a uno: los del bloque «Precio de nuestros VO», ya filtrado
                elegido = fila["abierto"] and precio.get("modelo") == f["modelo"]
                fila["coches"] = (precio.get("filas") or []) if elegido else []
                fila["sin_coches"] = fila["abierto"] and not fila["coches"]
            lista.append(fila)
        grupos.append({"tipo": tp, "nombre": ng.TIPOS[tp], "modelos": lista})
    motivos = []
    sel = [f for f in filas if f["tipo"] in tipos]
    if not any(f["mercado_dia"] for f in sel):
        motivos.append("Stock y precios: sin datos de Mercado todavía.")
    if not any(f["walcu_hasta"] for f in sel):
        motivos.append("Leads: sin carga de Walcu todavía.")
    if not any(f["negociaciones_hasta"] for f in sel):
        motivos.append("Negociaciones y ventas: sin las negociaciones de Walcu por fecha todavía.")
    hasta = max((f["negociaciones_hasta"] or f["walcu_hasta"] for f in sel
                 if f["negociaciones_hasta"] or f["walcu_hasta"]), default=None)
    dia_m = max((f["mercado_dia"] for f in sel if f["mercado_dia"]), default=None)
    return ng.bloque(origen, grupos=grupos, motivos=motivos, hasta=fmt.fecha(hasta) if hasta else None,
                     datos_del=_datos_del(dia_m, tipos, conc), hay_vo="VO" in tipos)


# --------------------------------------------------------------------------- Google Ads: calidad del clic (GA4)

COLS_CLIC = ("desde", "hasta", "tipo", "campana", "sesiones", "sesiones_interaccion", "tiempo_interaccion",
             "eventos_lead")


def calidad_clic(pg, origen: str | None, tipo: str) -> dict:
    dia = ng.ultimo_dia(pg, "panel_gads_campana", origen)
    if dia is None:
        return ng.bloque(origen, hay=False)
    tipos = ("VN", "VO") if tipo == "todo" else (tipo,)
    filas = [dict(zip(COLS_CLIC, f)) for f in pg.execute(
        f"SELECT {', '.join(COLS_CLIC)} FROM panel_gads_campana WHERE origen = %s AND dia = %s "
        "ORDER BY tipo, sesiones DESC, campana", (origen, dia))]
    salida = []
    for f in filas:
        if f["tipo"] not in tipos:
            continue
        s = f["sesiones"]
        salida.append({"tipo": f["tipo"], "campana": f["campana"], "sesiones": fmt.miles(s),
                       "interaccion": fmt.porcentaje(f["sesiones_interaccion"] / s * 100 if s else None, 0),
                       "segundos": fmt.miles(float(f["tiempo_interaccion"]) / s) if s else fmt.GUION,
                       "leads": fmt.decimal(f["eventos_lead"] / s * 100, 1) if s else fmt.GUION,
                       "total": f["campana"].startswith("(todas")})
    if not salida:
        return ng.bloque(origen, hay=False)
    return ng.bloque(origen, filas=salida, desde=fmt.fecha(filas[0]["desde"]), hasta=fmt.fecha(filas[0]["hasta"]))
