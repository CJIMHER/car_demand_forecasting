"""Bloque «Google Ads» de Marketing y su tarjeta en Dirección (panel_gads_mes y panel_gads_etiqueta, ingesta/gads.py).

Inversión por mes de factura, sin repartir por semanas: últimos meses completos y años. Solo sumas y cocientes de
filas ya preparadas. Sin alertas ni decisiones: no hay criterios del responsable de marketing todavía.
"""

from __future__ import annotations

from datetime import date

from ingesta import gads
from ingesta.concesionario import Concesionario
from panel import formato as fmt
from panel import negocio as ng

NOMBRES = {"google_ads": "Con etiqueta de Google Ads", "meta": "Con etiqueta de Meta",
           "sin_etiqueta": "Sin etiqueta (orgánico, directo y Google Ads sin etiquetar)", "otros": "Con otra etiqueta"}
TRIMESTRES = 8


def _euros(x: float | None) -> str:
    return fmt.GUION if x is None else f"{fmt.miles(x)} €"


def _tipos(tipo: str) -> tuple[str, ...]:
    return gads.TIPOS if tipo == "todo" else (tipo,)


def _cifras(nombre: str, r: dict) -> dict:
    return {"nombre": nombre, "inversion": _euros(r["inversion"]), "leads": fmt.miles(r["leads"]),
            "citas": fmt.miles(r["citas"]), "ventas": fmt.miles(r["ventas"]), "cpl": _euros(r["coste_lead"]),
            "cpc": _euros(r["coste_cita"]), "cpv": _euros(r["coste_venta"]), "citas_prov": r["citas_prov"],
            "ventas_prov": r["ventas_prov"]}


def _periodo(meses: list[date]) -> str:
    a, b = meses[0], meses[-1]
    return (f"{gads.MESES[a.month - 1]}" + (f" {a.year}" if a.year != b.year else "")
            + f"–{gads.MESES[b.month - 1]} {b.year}")


def _regla(conc: Concesionario) -> str:
    return ("Webs del grupo: todo lo que entra por cualquier web del grupo o por «Google Ads» cuenta como Google Ads"
            + (", salvo la que llega con etiqueta de Meta" if conc.gads_meta_a_meta else ""))


def ultimos(pg, origen: str | None, tipo: str, conc: Concesionario) -> dict:
    """Los últimos meses completos: una fila por tipo y, en «Todo», el total."""
    filas = gads.leer_meses(pg, origen)
    if not filas:
        return ng.bloque(origen, hay=False)
    meses = gads.ventana(filas, gads.cargar_config().ventana_meses)
    de = {t: gads.sumar([f for f in filas if f["tipo"] == t and f["mes"] in meses]) for t in _tipos(tipo)}
    total = gads.sumar([f for f in filas if f["tipo"] in _tipos(tipo) and f["mes"] in meses])
    tabla = [{"tipo": t, **_cifras(ng.TIPOS[t], r)} for t, r in de.items()]
    if tipo == "todo":
        tabla.append({"tipo": "todo", **_cifras("Total", total)})
    fuentes = {f["fuente_inversion"] for f in filas if f["mes"] in meses}
    return ng.bloque(origen, filas=tabla, total=_cifras("Total", total), periodo=_periodo(meses), n_meses=len(meses),
                     segun_facturas="facturas" in fuentes, tipo=tipo, regla=_regla(conc))


def _referencia(filas: list[dict], tipo: str) -> list[dict]:
    salida = []
    for t in (*_tipos(tipo), *(("todo",) if tipo == "todo" else ())):
        nombre = "Total" if t == "todo" else t
        salida += [{"tipo": t, "anio": r["anio"], **_cifras(f"{nombre} {r['periodo']}", r)}
                   for r in gads.referencias(filas, t)]
    return salida


def _web(pg, origen: str | None, tipo: str) -> list[dict]:
    """De dónde vienen los leads de la web, por trimestre: leads y tasa de cita de cada etiqueta."""
    filas = [f for f in gads.leer_etiquetas(pg, origen) if f["tipo"] in _tipos(tipo)]
    salida = []
    for q in sorted({f["trimestre"] for f in filas})[-TRIMESTRES:]:
        celdas = []
        for e in NOMBRES:
            de = [f for f in filas if (f["trimestre"], f["etiqueta"]) == (q, e)]
            leads, citas = sum(f["leads"] for f in de), sum(f["citas"] for f in de)
            celdas.append({"etiqueta": e, "leads": fmt.miles(leads), "citas": fmt.miles(citas),
                           "tasa": fmt.porcentaje(citas / leads * 100 if leads else None, 0)})
        salida.append({"trimestre": f"{(q.month + 2) // 3}.º trim. {q.year}", "celdas": celdas,
                       "provisional": any(not f["citas_completas"] for f in filas if f["trimestre"] == q)})
    return salida


def marketing(pg, origen: str | None, tipo: str, conc: Concesionario) -> dict:
    u = ultimos(pg, origen, tipo, conc)
    web = _web(pg, origen, tipo) if origen else []
    u.update(regla=_regla(conc), hay=bool(u["hay"] or web), hay_meses=u["hay"], web=web, etiquetas=list(NOMBRES.values()),
             referencias=_referencia(gads.leer_meses(pg, origen), tipo) if u["hay"] else [])
    return u
