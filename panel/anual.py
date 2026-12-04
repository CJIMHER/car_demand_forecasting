"""Bloque «Comparación anual (por fechas)» de Marketing y su tarjeta en Dirección (panel_comparacion_anual,
ingesta/comparacion_anual.py).

Por fechas, como Walcu y Meta: gasto del periodo, leads, negociaciones abiertas y ventas cerradas en él. Meta y Google
Ads por separado, VN y VO por separado. Solo sumas y cocientes de filas ya preparadas; sin alertas ni decisiones.
"""

from __future__ import annotations

from datetime import date

from ingesta import comparacion_anual as ca
from panel import formato as fmt
from panel import negocio as ng

CANALES = {"meta": "Meta", "google_ads": "Google Ads"}
MEDIDAS = (("gasto", "Gasto"), ("leads", "Leads"), ("negociaciones", "Negociaciones abiertas"),
           ("ventas", "Ventas cerradas"), ("por_lead", "€ / lead"), ("por_negociacion", "€ / negociación"),
           ("por_venta", "€ / venta"))
ABREV = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _dia(d: date) -> str:
    return f"{d.day} {ABREV[d.month - 1]}"


def _columna(f: dict) -> str:
    return str(f["anio"]) if f["periodo"] == "completo" else f"{f['anio']} hasta el {_dia(f['hasta'])}"


def _euros(cents) -> str:
    return fmt.GUION if cents is None else f"{fmt.miles(cents / 100)} €"


def _coste(f: dict, n: str) -> int | None:
    return None if f["gasto_cents"] is None or not f[n] else f["gasto_cents"] / f[n]


def cifras(f: dict) -> dict:
    """Las medidas de una fila, con texto."""
    return {"gasto": _euros(f["gasto_cents"]), "leads": fmt.miles(f["leads"]),
            "negociaciones": fmt.miles(f["negociaciones"]), "ventas": fmt.miles(f["ventas"]),
            **{f"por_{k[:-1] if k != 'negociaciones' else 'negociacion'}": _euros(_coste(f, k))
               for k in ("leads", "negociaciones", "ventas")}}


def _orden(f: dict) -> tuple:
    return (f["anio"], f["periodo"] == "hasta_dia")


def marketing(pg, origen: str | None, tipo: str) -> dict:
    dia, filas = ca.leer(pg, origen)
    if not filas:
        return ng.bloque(origen, hay=False)
    periodos = sorted({(f["anio"], f["periodo"]): f for f in filas}.values(), key=_orden)
    columnas = [_columna(p) for p in periodos]
    tipos = ("VN", "VO") if tipo == "todo" else (tipo,)
    de = {(f["anio"], f["periodo"], f["canal"], f["tipo"]): f for f in filas}
    tablas = []
    for t in tipos:
        for canal, nombre in CANALES.items():
            celdas = [cifras(de[(p["anio"], p["periodo"], canal, t)]) for p in periodos]
            tablas.append({"tipo": t, "canal": canal, "titulo": f"{nombre} · {ng.TIPOS[t]}",
                           "filas": [{"clave": k, "nombre": n, "valores": [c[k] for c in celdas]} for k, n in MEDIDAS]})
    sin_asignar = [(c, de.get((p["anio"], p["periodo"], "meta", ca.SIN_ASIGNAR), {}).get("gasto_cents"))
                   for c, p in zip(columnas, periodos)]
    sin_asignar = [f"{c}: {_euros(g)}" for c, g in sin_asignar if g]
    faltan = [c for c, p in zip(columnas, periodos) if p["semanas_walcu"] < p["semanas"]]
    sin_neg = [c for c, p in zip(columnas, periodos) if not p["semanas_negociaciones"]]
    incompletas = [c for c, p in zip(columnas, periodos) if 0 < p["semanas_negociaciones"] < p["semanas"]]
    return ng.bloque(origen, columnas=columnas, tablas=tablas, corte=_dia(dia),
                     sin_asignar="; ".join(sin_asignar), faltan_walcu=", ".join(faltan),
                     sin_negociaciones=", ".join(sin_neg), negociaciones_incompletas=", ".join(incompletas),
                     tipo=tipo)


def direccion(pg, origen: str | None, tipo: str) -> dict:
    """Coste por venta del año en curso por fechas, por canal y tipo."""
    dia, filas = ca.leer(pg, origen)
    if not filas:
        return ng.bloque(origen, hay=False)
    anio = max(f["anio"] for f in filas)
    tipos = ("VN", "VO") if tipo == "todo" else (tipo,)
    tarjetas = []
    for f in filas:
        if f["anio"] == anio and f["periodo"] == "hasta_dia" and f["tipo"] in tipos:
            tarjetas.append({"canal": f["canal"], "tipo": f["tipo"],
                             "etiqueta": f"{CANALES[f['canal']]} · {f['tipo']}", "valor": _euros(_coste(f, "ventas")),
                             "sub": f"{_euros(f['gasto_cents'])} · {fmt.miles(f['ventas'])} ventas cerradas"})
    tarjetas.sort(key=lambda x: (tipos.index(x["tipo"]), list(CANALES).index(x["canal"])))
    return ng.bloque(origen, tarjetas=tarjetas, periodo=f"{anio} hasta el {_dia(dia)}")
