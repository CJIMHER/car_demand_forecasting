"""Datos de ejemplo del panel: rellenan las tablas del contrato (docs/contrato_panel.md) con filas
origen = 'ejemplo', para ver Dirección, Ventas y Marketing antes de conectar Walcu, GA4 y Meta.

    python -m panel.ejemplo cargar     (make ejemplo-cargar)
    python -m panel.ejemplo borrar     (make ejemplo-borrar)

- Solo funcionan con PANEL_PERMITE_EJEMPLO=1 (en el servidor, en el .env).
- Solo tocan las filas origen = 'ejemplo' de las tablas del contrato. Nunca escriben en las tablas de
  hechos, en las panel_mercado_* ni en las filas reales.
- Deterministas: el mismo día da las mismas filas. Coherentes entre vistas: las alertas de Dirección
  citan vehículos de Ventas (por número de stock) y campañas de Marketing (por campana_id); los
  leads de Ventas son la suma de los de Marketing; el stock de Dirección es el de Ventas.
- Nada se ajusta ni se calcula como lo hará un modelo: las cifras de modelo (probabilidades,
  curvas, bandas) se escriben directamente, con su p10, p50 y p90, versión «ejemplo» y su n.
- Modelos de la marca configurada (config/concesionario.yaml, «modelos»); provincia, del mismo
  fichero. Ningún dato personal: vehículos por número de stock inventado y leads agregados.
"""

from __future__ import annotations

import argparse
import calendar
import math
import os
import random
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ingesta.concesionario import Concesionario, cargar as cargar_concesionario
from panel.contrato import EJEMPLO, TABLAS

SEMILLA = 20261115
VERSION = "ejemplo"
UN_DIA = timedelta(days=1)

MOTORES = ("1.0 TSI", "1.5 TSI", "2.0 TDI")
ACABADOS = ("Life", "Style", "R-Line")
COLORES = ("blanco", "gris", "negro", "azul", "rojo")
CAMBIOS = ("manual", "DSG")
T_DIAS = list(range(0, 301, 10))
K_WEIBULL = 0.85        # forma < 1: cuanto más tiempo lleva un coche, menos probable que salga


class NoPermitido(Exception):
    pass


def permitido(entorno=os.environ) -> bool:
    return entorno.get("PANEL_PERMITE_EJEMPLO", "").strip() == "1"


# --------------------------------------------------------------------------- utilidades

def _s(t: float, lam: float) -> float:
    return math.exp(-((t / lam) ** K_WEIBULL))


def _p90(a: int, lam: float) -> float:
    """P(venta en los próximos 90 días | lleva a días) = 1 − S(a+90)/S(a)."""
    return 1 - _s(a + 90, lam) / _s(a, lam)


def _mediana(lam: float) -> float:
    return lam * math.log(2) ** (1 / K_WEIBULL)


def _r(x: float, n: int = 3) -> float:
    return round(x, n)


def _veredicto(obs: float, p10: float, p90: float) -> str:
    return "por_encima" if obs > p90 else ("por_debajo" if obs < p10 else "normal")


def _pct(x: float) -> str:
    return f"{round(x * 100)} %"


def _signo(x: int) -> str:
    return f"{x:+d}".replace("-", "−")


def _coma(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


# --------------------------------------------------------------------------- generación

def generar(hoy: date, conc: Concesionario) -> dict[str, list[dict]]:
    """Filas de ejemplo de cada tabla del contrato para el día `hoy` (sin dia, origen ni calculado_at)."""
    if not conc.modelos_vn or not conc.modelos_vo:
        raise ValueError("config/concesionario.yaml: faltan los modelos de la marca («modelos: VN: [...] VO: [...]»)")
    r = random.Random(SEMILLA)
    filas: dict[str, list[dict]] = {t: [] for t in TABLAS}
    vn, vo = list(conc.modelos_vn), list(conc.modelos_vo)

    # ---- grupos (curvas de supervivencia) por tipo y modelo
    lam = {}
    for tipo, modelos, base in (("VN", vn, 85.0), ("VO", vo, 100.0)):
        for i, m in enumerate(modelos):
            lam[(tipo, m)] = base * (0.75 + 0.12 * ((i * 7) % 6)) * r.uniform(0.95, 1.05)
    lento = max(vn[:5], key=lambda m: lam[("VN", m)])      # el modelo VN que peor sale

    # ---- campañas activas y leads (Meta y Walcu)
    fin_meta = hoy - UN_DIA                                # Meta da los datos del día anterior
    # gasto: céntimos al día; cpm: € por mil impresiones; ctr: clics por impresión; conv: leads por clic
    # ámbito: VN, VO o ambos; una de ambos reparte sus leads entre VN y VO según el vehículo
    vo_campana = vo[1 % len(vo)]
    campanas = [
        {"campana_id": "EJ-C1", "titulo": f"{vn[2 % len(vn)]} · Oferta del mes", "tipo_campana": "modelo",
         "ambito": "VN", "modelo": vn[2 % len(vn)], "inicio": hoy - timedelta(days=26), "gasto": 6600, "cpm": 5.2,
         "ctr": 0.011, "conv": 0.017},
        {"campana_id": "EJ-C2", "titulo": f"{vn[1]} · Financiación", "tipo_campana": "modelo", "ambito": "VN",
         "modelo": vn[1], "inicio": hoy - timedelta(days=13), "gasto": 8600, "cpm": 5.6, "ctr": 0.012, "conv": 0.0095},
        {"campana_id": "EJ-C3", "titulo": f"{lento} · Entrega inmediata", "tipo_campana": "modelo", "ambito": "VN",
         "modelo": lento, "inicio": hoy - timedelta(days=48), "gasto": 5000, "cpm": 6.1, "ctr": 0.0062, "conv": 0.024},
        {"campana_id": "EJ-C4", "titulo": "Campaña general · Ventas de temporada", "tipo_campana": "general",
         "ambito": "ambos", "modelo": None, "inicio": hoy - timedelta(days=5), "gasto": 12000, "cpm": 4.8,
         "ctr": 0.010, "conv": 0.015},
        {"campana_id": "EJ-C5", "titulo": "Ocasión · Seminuevos con garantía", "tipo_campana": "general",
         "ambito": "VO", "modelo": None, "inicio": hoy - timedelta(days=34), "gasto": 4200, "cpm": 4.4,
         "ctr": 0.012, "conv": 0.016},
        {"campana_id": "EJ-C6", "titulo": f"{vo_campana} de ocasión · Financiación", "tipo_campana": "modelo",
         "ambito": "VO", "modelo": vo_campana, "inicio": hoy - timedelta(days=19), "gasto": 3100, "cpm": 5.0,
         "ctr": 0.0105, "conv": 0.0105},
    ]
    # Campañas ya terminadas (fuera de los últimos 28 días): «Qué dieron las campañas pasadas»
    terminadas = [
        {"campana_id": "EJ-C7", "titulo": f"{vn[0]} · Primavera", "tipo_campana": "modelo", "ambito": "VN",
         "modelo": vn[0], "inicio": hoy - timedelta(days=55), "fin": hoy - timedelta(days=32), "gasto": 5200,
         "cpm": 5.3, "ctr": 0.011, "conv": 0.016},
        {"campana_id": "EJ-C8", "titulo": "Ocasión · Fin de mes", "tipo_campana": "general", "ambito": "VO",
         "modelo": None, "inicio": hoy - timedelta(days=50), "fin": hoy - timedelta(days=36), "gasto": 3800,
         "cpm": 4.6, "ctr": 0.012, "conv": 0.015},
    ]
    leads: dict[tuple[date, str, str, str | None], list[int]] = {}

    def sumar(d, modelo, tipo, campana, n, r=r):
        citas = sum(r.random() < 0.34 for _ in range(n))
        ventas = sum(r.random() < 0.17 for _ in range(citas))
        f = leads.setdefault((d, modelo, tipo, campana), [0, 0, 0])
        f[0] += n
        f[1] += citas
        f[2] += ventas

    # Las terminadas, con su propio generador: las cifras de las demás no cambian
    r_terminadas = random.Random(SEMILLA + 2)
    for c, rg in [(c, r) for c in campanas] + [(c, r_terminadas) for c in terminadas]:
        d = max(c["inicio"], hoy - timedelta(days=56))
        while d <= c.get("fin", fin_meta):
            gasto = round(c["gasto"] * rg.uniform(0.8, 1.2))          # céntimos
            impresiones = round(gasto / 100 / c["cpm"] * 1000)
            clics = round(impresiones * c["ctr"] * rg.uniform(0.9, 1.1))
            conv = c["conv"]
            if c["campana_id"] == "EJ-C3" and d > fin_meta - timedelta(days=7):
                conv *= 0.42                                       # el coste por lead se dispara la última semana
            n = sum(rg.random() < conv for _ in range(clics))
            filas["panel_campana_dia"].append({
                "dia": d, "campana_id": c["campana_id"], "titulo": c["titulo"], "tipo_campana": c["tipo_campana"],
                "ambito": c["ambito"], "modelo": c["modelo"], "inicio": c["inicio"], "gasto_cents": gasto,
                "impresiones": impresiones, "clics": clics})
            for _ in range(n):
                tipo = c["ambito"] if c["ambito"] != "ambos" else ("VN" if rg.random() < 0.62 else "VO")
                modelo = c["modelo"] or rg.choice(vn[:6] if tipo == "VN" else vo[:6])
                sumar(d, modelo, tipo, c["campana_id"], 1, rg)
            d += UN_DIA
    d = hoy - timedelta(days=56)
    while d <= fin_meta:                                           # leads sin campaña (orgánicos)
        for tipo, modelos, base in (("VN", vn, 0.7), ("VO", vo, 0.45)):
            for i, m in enumerate(modelos):
                n = sum(r.random() < max(0.12, base - 0.08 * i) for _ in range(2))
                if n:
                    sumar(d, m, tipo, None, n)
        d += UN_DIA
    for (d, modelo, tipo, campana), (n, citas, ventas) in sorted(
            leads.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3] or "")):
        # Código postal (sesión criterios de Meta): de cada 10 leads, ~1 sin código postal y ~2 de fuera de
        # la zona cercana; determinista. Solo el recuento: nunca el código.
        con_cp = n - n // 10
        fuera = (con_cp * (2 + (d.toordinal() + len(modelo)) % 2)) // 10
        filas["panel_leads_dia"].append({"dia": d, "modelo": modelo, "tipo": tipo, "campana_id": campana, "leads": n,
                                         "citas": citas, "ventas": ventas, "leads_cp_zona": con_cp - fuera,
                                         "leads_cp_fuera": fuera})

    def leads_modelo(modelo, tipo, desde, hasta):
        return sum(v[0] for (d, m, t, _), v in leads.items() if m == modelo and t == tipo and desde <= d <= hasta)

    # ---- stock propio (Walcu) y riesgo de cada vehículo (modelo de supervivencia)
    activa = {(c["ambito"], c["modelo"]) for c in campanas if c["modelo"]}
    vehiculos = []
    n_id = 1001
    for tipo, modelos, total in (("VN", vn, 96), ("VO", vo, 46)):
        pesos = [1 / (i + 1.5) for i in range(len(modelos))]
        for _ in range(total):
            m = r.choices(modelos, pesos)[0]
            dias = int(min(330, r.expovariate(1 / 62)))
            if tipo == "VN":
                version = f"{'Pro' if m.upper().startswith('ID') else r.choice(MOTORES)} {r.choice(ACABADOS)}"
                detalle = f"{r.choice((95, 115, 150, 204))} CV · {r.choice(CAMBIOS)} · {r.choice(COLORES)}"
            else:
                version = f"{r.choice(MOTORES)} {r.choice(ACABADOS)}"
                detalle = f"{r.randint(2019, 2024)} · {r.randint(8, 95) * 1000:,} km".replace(",", ".")
            vehiculos.append({"stock_id": f"EJ{n_id}", "tipo": tipo, "modelo": m, "version": version,
                              "detalle": detalle, "dias_exposicion": dias,
                              "precio_cents": r.randint(150, 520) * 10_000})
            n_id += 1
    for v in vehiculos:
        filas["panel_stock_vehiculo"].append({"dia": hoy, **{k: v[k] for k in (
            "stock_id", "tipo", "modelo", "version", "dias_exposicion", "precio_cents")}})
    # Último día del mes anterior: los que ya estaban (con menos días) y algunos que se han vendido
    fin_mes_ant = hoy.replace(day=1) - UN_DIA
    delta = (hoy - fin_mes_ant).days
    for v in vehiculos:
        if v["dias_exposicion"] >= delta:
            filas["panel_stock_vehiculo"].append({"dia": fin_mes_ant, "stock_id": v["stock_id"], "tipo": v["tipo"],
                                                  "modelo": v["modelo"], "version": v["version"],
                                                  "dias_exposicion": v["dias_exposicion"] - delta,
                                                  "precio_cents": v["precio_cents"]})
    for tipo, modelos, objetivo in (("VN", vn, 92), ("VO", vo, 44)):
        ya = sum(1 for f in filas["panel_stock_vehiculo"] if f["dia"] == fin_mes_ant and f["tipo"] == tipo)
        for _ in range(max(0, objetivo - ya)):
            filas["panel_stock_vehiculo"].append({"dia": fin_mes_ant, "stock_id": f"EJ{n_id}", "tipo": tipo,
                                                  "modelo": r.choice(modelos), "version": r.choice(ACABADOS),
                                                  "dias_exposicion": int(r.expovariate(1 / 50)),
                                                  "precio_cents": r.randint(150, 520) * 10_000})
            n_id += 1

    l14_desde, l14_hasta = hoy - timedelta(days=14), hoy - UN_DIA
    for v in vehiculos:
        lm = lam[(v["tipo"], v["modelo"])]
        a = v["dias_exposicion"]
        p10, p50, p90 = sorted((_p90(a, lm * 1.18), _p90(a, lm), _p90(a, lm * 0.85)))
        precio = None if r.random() < 0.06 else _r(r.uniform(-3, 7.5), 1)
        similares = None if precio is None else r.randint(3, 26)
        sugerencia = ("revisar_precio" if p50 < 0.5 and precio is not None and precio > 3 else
                      "campana" if p50 < 0.5 else "mantener")
        filas["panel_riesgo_vehiculo"].append({
            "dia": hoy, "stock_id": v["stock_id"], "tipo": v["tipo"], "modelo": v["modelo"], "version": v["version"],
            "detalle": v["detalle"], "dias_exposicion": a, "grupo": f"{v['tipo']} · {v['modelo']}",
            "p_venta90_p10": _r(p10), "p_venta90_p50": _r(p50), "p_venta90_p90": _r(p90),
            "precio_mercado_pct": precio, "similares_n": similares,
            "campana_activa": (v["tipo"], v["modelo"]) in activa, "sugerencia": sugerencia,
            "leads_14": leads_modelo(v["modelo"], v["tipo"], l14_desde, l14_hasta),
            "leads_14_previos": leads_modelo(v["modelo"], v["tipo"], l14_desde - timedelta(days=14), l14_desde - UN_DIA),
            "modelo_version": VERSION, "n": 0})
    for (tipo, m), lm in lam.items():
        if not any(v["tipo"] == tipo and v["modelo"] == m for v in vehiculos):
            continue
        n_ep = r.randint(18, 90)
        bajo, alto = lm * 0.85, lm * 1.18
        filas["panel_curva_grupo"].append({
            "dia": hoy, "grupo": f"{tipo} · {m}", "descripcion": f"{m} {'nuevos' if tipo == 'VN' else 'de ocasión'}",
            "t_dias": T_DIAS, "s_p10": [_r(_s(t, bajo)) for t in T_DIAS], "s_p50": [_r(_s(t, lm)) for t in T_DIAS],
            "s_p90": [_r(_s(t, alto)) for t in T_DIAS],
            "mediana_p10": _r(_mediana(bajo), 0), "mediana_p50": _r(_mediana(lm), 0), "mediana_p90": _r(_mediana(alto), 0),
            "n": n_ep, "n_ventas": int(n_ep * r.uniform(0.5, 0.75)), "modelo_version": VERSION})
    n_grupo = {f["grupo"]: f["n"] for f in filas["panel_curva_grupo"]}
    for f in filas["panel_riesgo_vehiculo"]:
        f["n"] = n_grupo[f["grupo"]]

    # ---- ventas del mes frente a la banda prevista
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    ritmos = {"VN": 1.1, "VO": 0.67}
    reales = {}
    for tipo, ritmo in ritmos.items():
        acum, serie = 0, []
        for d in range(1, hoy.day + 1):
            acum += sum(r.random() < ritmo * 0.74 / 2 for _ in range(2))
            serie.append(acum)
        reales[tipo] = serie
    reales["todo"] = [a + b for a, b in zip(reales["VN"], reales["VO"])]
    ritmos["todo"] = ritmos["VN"] + ritmos["VO"]
    for tipo in ("VN", "VO", "todo"):
        for d in range(1, dias_mes + 1):
            p50 = ritmos[tipo] * d
            ancho = 1.28 * math.sqrt(p50) * 1.1
            filas["panel_ventas_mes"].append({
                "dia": hoy, "tipo": tipo, "dia_mes": d,
                "ventas_acumuladas": reales[tipo][d - 1] if d <= hoy.day else None,
                "previsto_p10": _r(max(0.0, p50 - ancho), 1), "previsto_p50": _r(p50, 1),
                "previsto_p90": _r(p50 + ancho, 1), "modelo_version": VERSION, "n": 36})

    # ---- atención frente a los rivales (Google Trends)
    mes_ant = fin_mes_ant.replace(day=1)
    puntos = (14, 9, 2, -3, -5, -8)
    atencion = {}
    orden_at = [vn[1], vn[3 % len(vn)], vn[4 % len(vn)], vn[2 % len(vn)], vn[5 % len(vn)], vn[0]]
    for m, p in zip(dict.fromkeys(orden_at), puntos):
        atencion[m] = p
        filas["panel_atencion_relativa"].append({"dia": hoy, "modelo": m, "mes": mes_ant, "relativo_puntos": p,
                                                 "n_competidores": 9})

    # ---- salud de las campañas activas
    desde28 = fin_meta - timedelta(days=27)
    stock_modelo = {(t, m): sum(1 for v in vehiculos if v["tipo"] == t and v["modelo"] == m)
                    for t, ms in (("VN", vn), ("VO", vo)) for m in ms}
    diseno = {  # (eslabón que falla, probabilidad de estar peor)
        "EJ-C1": (None, None), "EJ-C2": ("web", 0.78), "EJ-C3": ("anuncio", 0.95), "EJ-C4": (None, None),
        "EJ-C5": (None, None), "EJ-C6": ("calidad_lead", 0.74)}
    for c in campanas:
        dias_vida = (hoy - c["inicio"]).days
        propias = [f for f in filas["panel_campana_dia"] if f["campana_id"] == c["campana_id"]]
        gasto = sum(f["gasto_cents"] for f in propias) / 100
        imp = sum(f["impresiones"] for f in propias)
        clics = sum(f["clics"] for f in propias)
        nl = sum(v[0] for (d, m, t, cp), v in leads.items() if cp == c["campana_id"])
        nc = sum(v[1] for (d, m, t, cp), v in leads.items() if cp == c["campana_id"])
        valores = {
            "entrega": ("Coste por mil impresiones", "€", "bajo", gasto / imp * 1000 if imp else None),
            "anuncio": ("Clics por impresión", "%", "alto", clics / imp * 100 if imp else None),
            "web": ("Leads por clic", "%", "alto", nl / clics * 100 if clics else None),
            "calidad_lead": ("Citas por lead", "%", "alto", nc / nl * 100 if nl else None),
            "stock": ("Unidades del modelo en stock", "uds", "alto",
                      stock_modelo.get((c["ambito"], c["modelo"])) if c["modelo"] else None),
        }
        falla, prob_falla = diseno[c["campana_id"]]
        for eslabon, (medida, unidad, mejor, valor) in valores.items():
            sin = dias_vida < 7 or valor is None
            if sin:
                filas["panel_campana_salud"].append({
                    "dia": hoy, "campana_id": c["campana_id"], "dias_vida": dias_vida, "eslabon": eslabon,
                    "medida": medida, "unidad": unidad, "mejor": mejor, "valor": None if valor is None else _r(valor, 2),
                    "ref_p10": None, "ref_p50": None, "ref_p90": None, "prob_peor": None, "estado": "sin_datos",
                    "modelo_version": VERSION, "n": 31 if valor is not None else 0})
                continue
            if eslabon == falla:
                prob = prob_falla
                ref50 = valor * (1.75 if mejor == "alto" else 0.6)
            else:
                prob = _r(r.uniform(0.15, 0.55), 2)
                ref50 = valor * (r.uniform(0.88, 1.02) if mejor == "alto" else r.uniform(0.98, 1.12))
            estado = "revisar" if prob >= 0.9 else ("vigilar" if prob >= 0.7 else "bien")
            filas["panel_campana_salud"].append({
                "dia": hoy, "campana_id": c["campana_id"], "dias_vida": dias_vida, "eslabon": eslabon,
                "medida": medida, "unidad": unidad, "mejor": mejor, "valor": _r(valor, 2),
                "ref_p10": _r(ref50 * 0.8, 2), "ref_p50": _r(ref50, 2), "ref_p90": _r(ref50 * 1.22, 2),
                "prob_peor": prob, "estado": estado, "modelo_version": VERSION, "n": 31})

    # ---- recomendación por modelo (reglas)
    def cpv(modelo):
        g = sum(f["gasto_cents"] for f in filas["panel_campana_dia"]
                if f["modelo"] == modelo and f["ambito"] == "VN" and desde28 <= f["dia"] <= fin_meta) / 100
        v = sum(v[2] for (d, m, t, cp), v in leads.items() if m == modelo and t == "VN" and cp
                and desde28 <= d <= fin_meta)
        return g / v if v and g else None

    def viejos(modelo, tipo="VN"):
        return sum(1 for v in vehiculos if v["modelo"] == modelo and v["tipo"] == tipo
                   and v["dias_exposicion"] > conc.objetivo_antiguedad_dias)

    c3 = [f for f in filas["panel_campana_dia"] if f["campana_id"] == "EJ-C3"]
    def _cpl(desde, hasta):
        g = sum(f["gasto_cents"] for f in c3 if desde <= f["dia"] <= hasta) / 100
        n = sum(v[0] for (d, m, t, cp), v in leads.items() if cp == "EJ-C3" and desde <= d <= hasta)
        return g / n if n else None
    cpl7, cpl28 = _cpl(fin_meta - timedelta(days=6), fin_meta), _cpl(desde28, fin_meta)
    ratio = (cpl7 / cpl28) if cpl7 and cpl28 else 2.0
    recomendaciones = []
    m_aum = vn[1]
    recomendaciones.append((m_aum, "aumentar",
                            f"El interés frente a sus rivales sube, "
                            f"{viejos(m_aum)} unidades llevan más de 60 días"
                            + (f" y su coste por venta es de {round(cpv(m_aum))} €." if cpv(m_aum) else ".")))
    for m in (vn[2 % len(vn)], vn[3 % len(vn)]):
        if m in (m_aum, lento):
            continue
        recomendaciones.append((m, "mantener", (f"Coste por venta de {round(cpv(m))} €. " if cpv(m) else "")
                                + "El interés frente a sus rivales está estable: revisar en dos semanas."))
    recomendaciones.append((lento, "cambiar", f"El coste por lead de la última semana es {_coma(ratio)} veces su "
                                              f"media de 28 días. Cambiar la creatividad antes de invertir más."))
    m_red = vn[0] if vn[0] not in (m_aum, lento) else vn[5 % len(vn)]
    recomendaciones.append((m_red, "reducir", "El interés frente a sus rivales baja "
                                              f"y solo {viejos(m_red)} unidades llevan más de 60 días."))
    for m, accion, motivo in recomendaciones:
        filas["panel_recomendacion_modelo"].append({"dia": hoy, "tipo": "VN", "modelo": m, "accion": accion,
                                                    "motivo": motivo, "modelo_version": VERSION, "n": 28})
    # Ocasión: por modelo del stock de ocasión (unidades que superan el objetivo de antigüedad y precio)
    objetivo = conc.objetivo_antiguedad_dias
    en_vo = sorted({v["modelo"] for v in vehiculos if v["tipo"] == "VO"},
                   key=lambda m: (-viejos(m, "VO"), m))
    for i, m in enumerate(en_vo[:4]):
        unidades = sum(1 for v in vehiculos if v["tipo"] == "VO" and v["modelo"] == m)
        if i == 0:
            accion, motivo = "aumentar", (f"{viejos(m, 'VO')} de sus {unidades} unidades de ocasión superan los "
                                          f"{objetivo} días: conviene darles salida.")
        elif i == len(en_vo[:4]) - 1:
            accion, motivo = "reducir", (f"Solo {viejos(m, 'VO')} de sus {unidades} unidades de ocasión superan los "
                                         f"{objetivo} días: se venden sin ayuda.")
        else:
            accion, motivo = "mantener", (f"{unidades} unidades de ocasión, {viejos(m, 'VO')} por encima de "
                                          f"{objetivo} días: revisar en dos semanas.")
        filas["panel_recomendacion_modelo"].append({"dia": hoy, "tipo": "VO", "modelo": m, "accion": accion,
                                                    "motivo": motivo, "modelo_version": VERSION, "n": 28})

    # ---- seis semanas siguientes para una campaña general
    estacional = {1: 0.84, 2: 0.93, 3: 1.08, 4: 1.0, 5: 1.04, 6: 1.12, 7: 1.06, 8: 0.78, 9: 0.97, 10: 1.02,
                  11: 1.0, 12: 0.9}
    lunes = hoy + timedelta(days=7 - hoy.weekday())
    # Por tipo: la venta esperada de VN, de VO y de las dos (el VO es menos estacional)
    for tipo_s, amplitud in (("todo", 1.0), ("VN", 1.15), ("VO", 0.6)):
        n_viejos = sum(1 for v in vehiculos if v["dias_exposicion"] > 90 and tipo_s in ("todo", v["tipo"]))
        for i in range(6):
            s = lunes + timedelta(weeks=i)
            dias = [s + timedelta(days=k) for k in range(7)]
            motivos = []
            ind = (1 + (estacional[s.month] - 1) * amplitud) * r.uniform(0.97, 1.03)
            motivos.append({"tipo": "estacionalidad",
                            "texto": ("Semanas de más ventas que la media del año" if ind >= 1.03 else
                                      "Semanas de menos ventas que la media del año" if ind <= 0.95 else
                                      "Ventas en la media del año")})
            festivos = [d for d in dias if (d.month, d.day) in ((12, 6), (12, 8), (12, 25), (1, 1), (1, 6))]
            if festivos:
                ind *= 0.9
                motivos.append({"tipo": "calendario", "texto": f"Festivo el {festivos[0].day}/{festivos[0].month}: "
                                                               "menos visitas al concesionario"})
            elif s.day <= 7 or (s + timedelta(days=6)).day <= 7:
                motivos.append({"tipo": "calendario", "texto": "Principio de mes: más solicitudes de financiación"})
            if i < 2:
                motivos.append({"tipo": "stock_envejecido", "texto": f"{n_viejos} vehículos superan los 90 días"})
            if i in (1, 2) and tipo_s != "VO":
                motivos.append({"tipo": "atencion", "texto": f"{vn[1]}: el interés frente a sus rivales sube"})
            if i in (3, 4):
                motivos.append({"tipo": "presion_competencia",
                                "texto": f"Más anuncios de otros concesionarios en {conc.provincia}"})
                ind *= 0.96
            nivel = "favorable" if ind >= 1.03 else ("poco_favorable" if ind <= 0.92 else "normal")
            filas["panel_semana_campana"].append({
                "dia": hoy, "tipo": tipo_s, "semana": s, "nivel": nivel, "indice_p10": _r(ind * 0.88, 2),
                "indice_p50": _r(ind, 2), "indice_p90": _r(ind * 1.12, 2), "motivos": motivos,
                "modelo_version": VERSION, "n": 6})

    # ---- campañas terminadas frente a lo esperado sin campaña
    # Una fila «todo» por campaña; las de ambos, además, una por tipo con sus leads y ventas
    # (observado, esperado sin campaña p50): (leads VN, leads VO) y (ventas VN, ventas VO)
    pasadas = [
        ("EJ-P1", f"{vn[0]} · Fin de stock", "VN", 150, 120, 6100, {"todo": ((98, 81), (8, 3))}),
        ("EJ-P2", f"{vn[3 % len(vn)]} · Financiación", "VN", 120, 95, 3900, {"todo": ((41, 46), (4, 4))}),
        ("EJ-P3", "Campaña general · Primavera", "ambos", 230, 200, 9800,
         {"VN": ((118, 86), (9, 7)), "VO": ((44, 34), (3, 3))}),
        ("EJ-P4", f"{vn[4 % len(vn)]} · Oferta", "VN", 300, 272, 2700, {"todo": ((27, 39), (2, 4))}),
        ("EJ-P5", "Ocasión · Fin de semana de seminuevos", "VO", 90, 86, 2200, {"todo": ((63, 38), (7, 3))}),
        ("EJ-P6", "Campaña general · Rebajas de enero", "ambos", 310, 290, 7600,
         {"VN": ((71, 74), (5, 6)), "VO": ((39, 33), (4, 2))}),
    ]
    for cid, titulo, ambito, ini, fin, gasto, por_tipo in pasadas:
        if ambito == "ambos":
            por_tipo["todo"] = tuple(tuple(x + y for x, y in zip(por_tipo["VN"][k], por_tipo["VO"][k]))
                                     for k in (0, 1))      # leads y ventas: VN + VO
        for tipo, ((leads_obs, leads_sin), (ventas_obs, ventas_sin)) in por_tipo.items():
            lp = (round(leads_sin * 0.8), leads_sin, round(leads_sin * 1.22))
            vp = (max(0, round(ventas_sin * 0.5)), ventas_sin, round(ventas_sin * 1.7 + 1))
            filas["panel_campana_resultado"].append({
                "dia": hoy, "campana_id": cid, "titulo": titulo, "ambito": ambito, "tipo": tipo,
                "inicio": hoy - timedelta(days=ini), "fin": hoy - timedelta(days=fin), "gasto_cents": gasto * 100,
                "leads": leads_obs, "leads_sin_p10": lp[0], "leads_sin_p50": lp[1], "leads_sin_p90": lp[2],
                "ventas": ventas_obs, "ventas_sin_p10": vp[0], "ventas_sin_p50": vp[1], "ventas_sin_p90": vp[2],
                "veredicto_leads": _veredicto(leads_obs, *lp[::2]), "veredicto_ventas": _veredicto(ventas_obs, *vp[::2]),
                "modelo_version": VERSION, "n": 24})

    # ---- alertas de hoy, sacadas de las filas anteriores
    alertas = []
    hoy_todo = next(f for f in filas["panel_ventas_mes"] if f["tipo"] == "todo" and f["dia_mes"] == hoy.day)
    if hoy_todo["ventas_acumuladas"] < hoy_todo["previsto_p10"]:
        alertas.append({"regla": "desvio_ventas", "tema": "ventas", "tipo": None, "destinatarios": ["direccion", "ventas"],
                        "nivel": "aviso", "abierta_desde": hoy - timedelta(days=3),
                        "texto": f"Ventas del mes por debajo de lo previsto: {hoy_todo['ventas_acumuladas']} frente a "
                                 f"{math.ceil(hoy_todo['previsto_p10'])}–{math.floor(hoy_todo['previsto_p90'])}."})
    riesgo = filas["panel_riesgo_vehiculo"]
    candidatos = [f for f in riesgo if f["dias_exposicion"] > 90 and f["p_venta90_p50"] < 0.5]
    citado = None
    if candidatos:
        f = max(candidatos, key=lambda x: (x["dias_exposicion"], x["stock_id"]))
        citado = f["stock_id"]
        alertas.append({"regla": "riesgo_inmovilizacion", "tema": "stock", "tipo": f["tipo"],
                        "destinatarios": ["ventas", "direccion"], "nivel": "aviso", "abierta_desde": hoy,
                        "stock_id": f["stock_id"], "modelo": f["modelo"],
                        "texto": f"{f['modelo']} {f['version']} ({f['stock_id']}) lleva {f['dias_exposicion']} días; "
                                 f"su probabilidad de venderse en 90 días es del {_pct(f['p_venta90_p50'])} "
                                 f"({_pct(f['p_venta90_p10'])}–{_pct(f['p_venta90_p90'])})."})
    alertas.append({"regla": "coste_campana", "tema": "campanas", "tipo": "VN", "destinatarios": ["marketing"],
                    "nivel": "aviso", "abierta_desde": hoy, "campana_id": "EJ-C3", "modelo": lento,
                    "texto": f"{campanas[2]['titulo']}: el coste por lead de la última semana es {_coma(ratio)} veces "
                             f"su media de 28 días."})
    caros = [f for f in riesgo if f["precio_mercado_pct"] is not None and f["precio_mercado_pct"] > 2
             and f["similares_n"] and f["stock_id"] != citado]
    if caros:
        f = max(caros, key=lambda x: (x["similares_n"], x["stock_id"]))
        alertas.append({"regla": "presion_mercado", "tema": "mercado", "tipo": f["tipo"], "destinatarios": ["ventas"],
                        "nivel": "info", "abierta_desde": hoy - timedelta(days=2), "stock_id": f["stock_id"],
                        "modelo": f["modelo"],
                        "texto": f"{f['modelo']} {f['version']} ({f['stock_id']}): {f['similares_n']} unidades similares "
                                 f"en {conc.provincia}, de media un {_coma(f['precio_mercado_pct'])} % más baratas."})
    alertas.append({"regla": "oportunidad_campana", "tema": "campanas", "tipo": "VN", "destinatarios": ["marketing"],
                    "nivel": "info", "abierta_desde": hoy - timedelta(days=6), "modelo": vn[1],
                    "texto": f"{vn[1]}: el interés frente a sus rivales sube; buen momento para una campaña."})
    for i, a in enumerate(alertas, 1):
        filas["panel_alertas"].append({"dia": hoy, "alerta_id": f"EJ-A{i}", "stock_id": None, "campana_id": None,
                                       "modelo": None, **a})

    # ---- tráfico de la web por canal (GA4): 56 días, por canal y tipo de la página de destino.
    # Generador aparte para no mover las cifras de los demás bloques.
    rt = random.Random(SEMILLA + 1)
    # canal: sesiones al día, fracción con interacción, eventos clave por sesión, reparto VN / VO / sin tipo
    canales = {"organica": (120, 0.62, 0.030, (0.35, 0.30, 0.35)), "directo": (70, 0.55, 0.025, (0.15, 0.15, 0.70)),
               "meta": (55, 0.40, 0.020, (0.50, 0.30, 0.20)), "google_ads": (45, 0.58, 0.040, (0.55, 0.30, 0.15)),
               "portales": (25, 0.66, 0.050, (0.05, 0.85, 0.10)), "referencia": (12, 0.50, 0.015, (0.30, 0.30, 0.40)),
               "correo": (6, 0.70, 0.060, (0.40, 0.40, 0.20)), "otros": (4, 0.35, 0.010, (0.20, 0.20, 0.60))}
    for i in range(2 * 28):
        d = fin_meta - timedelta(days=i)
        crece = 1.0 if i < 28 else 0.9                     # los 28 días anteriores, algo menos
        for canal, (base, inter, ev, reparto) in canales.items():
            total = max(1, round(base * crece * (0.8 if d.weekday() >= 5 else 1.0) * rt.uniform(0.85, 1.15)))
            for tipo, parte in zip(("VN", "VO", "sin_tipo"), reparto):
                s = round(total * parte)
                if not s:
                    continue
                si = min(s, round(s * inter * rt.uniform(0.9, 1.1)))
                filas["panel_trafico_canal_dia"].append({"dia": d, "canal": canal, "tipo": tipo, "sesiones": s,
                                                         "sesiones_interaccion": si,
                                                         "eventos_clave": round(s * ev * rt.uniform(0.7, 1.3))})

    # ---- campaña de otra marca del grupo en la misma cuenta (solo se cuenta)
    for i in range(10):
        filas["panel_campana_otra_marca"].append({"dia": fin_meta - timedelta(days=i), "campana_id": "EJ-OM1",
                                                  "titulo": "Otra marca del grupo · Oferta", "gasto_cents": 2500,
                                                  "impresiones": 4000, "clics": 40})

    # ---- Meta y Walcu por campaña y semana, y referencias por año (sin azar: salen de las filas de arriba)
    _campana_semana(filas, fin_meta)
    _referencias(filas, fin_meta)
    _precio_vo(filas, hoy, conc)
    _salidas(filas, hoy, conc)
    _ventas_crm(filas, hoy, conc)
    _campana_general(filas, hoy)
    _prevision(filas, hoy, conc)
    _google_ads(filas, hoy)
    _comparacion_anual(filas, hoy)
    _modelos(filas, hoy, conc)
    _direccion(filas, hoy)
    return filas


def _direccion(filas: dict[str, list[dict]], hoy: date) -> None:
    """Meses por canal y tipo (Dirección) y vendedores por mes: cifras fijas, sin azar."""
    from ingesta import direccion as idir
    corte = hoy - timedelta(days=2)
    base = {("meta", "VN"): (2400, 30, 14, 4), ("google_ads", "VN"): (3800, 26, 11, 3), ("otros", "VN"): (None, 12, 5, 1),
            ("meta", "VO"): (1500, 18, 7, 1), ("google_ads", "VO"): (950, 10, 4, 2), ("otros", "VO"): (None, 9, 3, 1)}
    for i, (mes, periodo, hasta) in enumerate(idir.meses(corte)):
        fr = min(1.0, hasta.day / idir.fin_de_mes(mes).day)
        for (canal, tipo), (g, leads, negs, ventas) in base.items():
            k = 1 + ((i * 7 + len(canal)) % 5 - 2) / 10
            filas["panel_direccion_mes"].append({
                "dia": corte, "mes": mes, "periodo": periodo, "hasta": hasta, "canal": canal, "tipo": tipo,
                "gasto_cents": None if g is None else round(g * k * fr * 100),
                "fuente_gasto": None if g is None else ("api" if canal == "meta" else "facturas"),
                "leads": round(leads * k * fr), "negociaciones": round(negs * k * fr), "ventas": round(ventas * k * fr),
                "semanas": 4, "semanas_walcu": 4, "semanas_negociaciones": 4})
    mes = date(hoy.year - 1, 1, 1)
    while mes < hoy.replace(day=1):
        for j, vendedor in enumerate(("Vendedor A", "Vendedor B", "Vendedor C")):
            for tipo in ("VN", "VO"):
                filas["panel_vendedor_mes"].append({"dia": hoy - timedelta(days=2), "mes": mes, "vendedor": vendedor,
                                                    "tipo": tipo, "negociaciones": 6 + j * 2 + mes.month % 3,
                                                    "vendidas": 1 + (j + mes.month) % 3})
        mes = idir.fin_de_mes(mes) + timedelta(days=1)


def _euros(cents: int) -> str:
    return f"{(cents + 50) // 100:,}".replace(",", ".") + " €"


# Precio provisional de nuestros VO: un coche por caso, para ver cada regla y cada nivel de comparación.
# (regla, precio frente a la mediana, días publicado, «al menos», nivel, comparables)
CASOS_PRECIO = (
    ("muy_por_encima", 1.14, 45, False, "segmento", 9),
    ("por_encima_parado", 1.04, 72, False, "sin_km", 6),
    ("en_precio_no_sale", 0.98, 104, False, "segmento", 11),
    ("barato", 0.86, 12, False, "segmento", 7),
    ("en_linea", 1.01, 20, False, "segmento", 8),
    ("en_linea", 1.00, 8, False, "comunidad", 4),
    ("sin_comparables", None, 33, False, None, 2),
    ("muy_por_encima", 1.12, 61, True, "sin_antiguedad", 5),
    ("en_linea", 0.95, 15, False, "segmento", 12),
    ("sin_precio", None, 5, False, "segmento", 6),
)
ACABADOS_EJEMPLO = ("Básico", "Medio", "Alto")
MOTORES_EJEMPLO = ("TSI 115 CV · Gasolina", "TDI 150 CV · Diésel · Automático", "TSI 150 CV · Gasolina · Automático")
AMPLIADO = {"segmento": "", "sin_km": ". Comparado sin el tramo de km",
            "sin_antiguedad": ". Comparado sin los tramos de antigüedad ni de km"}


def _precio_vo(filas: dict[str, list[dict]], hoy: date, conc: Concesionario) -> None:
    """panel_precio_vo: los mismos textos y órdenes que analitica/precio.py (lo comprueba una prueba)."""
    orden = {"muy_por_encima": 1, "por_encima_parado": 1, "en_precio_no_sale": 2, "barato": 3}
    vo = list(conc.modelos_vo)
    ant = [e for _, e in conc.tramos_antiguedad] or [None]
    km = [e for _, e in conc.tramos_km] or [None]
    for i, (regla, factor, dias, cota, nivel, n) in enumerate(CASOS_PRECIO):
        mediana = 1_450_000 + 120_000 * (i % 5)
        p25, p75 = mediana - 90_000, mediana + 110_000
        precio = None if regla == "sin_precio" else round(mediana * (factor or 1.0), -4)
        if nivel is None:
            p25 = mediana = p75 = None
        texto = {"muy_por_encima": f"Muy por encima del mercado: bajar a la mediana ({_euros(mediana or 0)})",
                 "por_encima_parado": f"Plantéate bajar a la mediana ({_euros(mediana or 0)})",
                 "en_precio_no_sale": "El precio está en mercado: revisa fotos, anuncio y leads",
                 "barato": f"Por debajo del mercado (p25: {_euros(p25 or 0)}): si tiene interés, hay margen",
                 "en_linea": "En línea con el mercado",
                 "sin_comparables": "Sin comparables suficientes",
                 "sin_precio": "Sin precio publicado: sin recomendación"}[regla]
        if regla not in ("sin_comparables", "sin_precio"):
            texto += AMPLIADO.get(nivel, f". Comparado sin tramos y ampliado a {conc.comunidad}")
        filas["panel_precio_vo"].append({
            "dia": hoy, "fuente": "vo", "id_anuncio": f"EJ-VO-{i + 1:03d}", "modelo": vo[i % len(vo)],
            "version": None, "acabado": ACABADOS_EJEMPLO[i % 3], "motor": MOTORES_EJEMPLO[(i // 3) % 3],
            "antiguedad": ant[i % len(ant)], "km": km[(i * 2) % len(km)], "precio_cents": precio,
            "dias_publicado": dias, "dias_cota": cota, "nivel": nivel,
            "zona": None if nivel is None else ("comunidad" if nivel == "comunidad" else "cercana"),
            "n_comparables": n, "p25_cents": p25, "mediana_cents": mediana, "p75_cents": p75,
            "regla": regla, "orden": orden.get(regla, 4), "recomendacion": texto,
        })


# Salidas de ejemplo: (tipo, índice del modelo, días antes de hoy, mes anterior, días publicado, precio frente
# a la mediana o None sin comparables)
CASOS_SALIDAS = (
    ("VO", 0, 2, False, 41, 0.97), ("VO", 1, 5, False, 88, 1.04), ("VO", 0, 9, False, 23, None),
    ("VO", 2, 20, False, 130, 1.10), ("VO", 3, 0, True, 64, 0.99), ("VO", 0, 6, True, 37, 1.02),
    ("VN", 0, 1, False, 55, 1.00), ("VN", 1, 12, False, 19, 0.96), ("VN", 0, 25, False, 102, None),
    ("VN", 2, 3, True, 71, 1.05), ("VN", 0, 15, True, 33, 0.98),
)


def _salidas(filas: dict[str, list[dict]], hoy: date, conc: Concesionario) -> None:
    """panel_salidas_stock: salidas del mes en curso y del anterior, con provisionales (últimos 14 días)."""
    inicio = hoy.replace(day=1)
    anterior = (inicio - UN_DIA).replace(day=1)
    km = [e for _, e in conc.tramos_km] or [None]
    for i, (tipo, m, atras, mes_anterior, dias, factor) in enumerate(CASOS_SALIDAS):
        modelos = list(conc.modelos_vo if tipo == "VO" else conc.modelos_vn)
        dia = (anterior + timedelta(days=min(atras, 27))) if mes_anterior else max(inicio, hoy - timedelta(days=atras))
        mediana = 1_650_000 + 150_000 * (i % 4) if tipo == "VO" else 2_900_000 + 200_000 * (i % 3)
        filas["panel_salidas_stock"].append({
            "dia": dia, "tipo": tipo, "fuente": "vo" if tipo == "VO" else "vn", "id_anuncio": f"EJ-SAL-{i + 1:03d}",
            "modelo": modelos[m % len(modelos)], "version": None, "acabado": ACABADOS_EJEMPLO[i % 3],
            "motor": MOTORES_EJEMPLO[i % 3], "anio": 2021 + i % 4 if tipo == "VO" else None,
            "km": km[i % len(km)] if tipo == "VO" else None, "color": ("Blanco", "Gris", "Negro", "Azul")[i % 4],
            "precio_cents": round(mediana * (factor or 1.0), -4), "dias_publicado": dias, "dias_cota": i == 3,
            "ultimo_dia": dia - UN_DIA, "provisional": (hoy - dia).days < 14,
            "nivel": None if factor is None else ("segmento" if tipo == "VO" else "sin_antiguedad"),
            "n_comparables": 2 if factor is None else 6 + i,
            "mediana_cents": None if factor is None else mediana,
        })


# Ventas del CRM de ejemplo: (tipo, índice del modelo, ventas del mes anterior, ventas del mes en curso)
CASOS_VENTAS_CRM = (("VN", 0, 9, 5), ("VN", 1, 6, 4), ("VN", 2, 3, 1), ("VO", 0, 7, 3), ("VO", 1, 4, 2),
                    ("VO", 3, 2, 0))


def _ventas_crm(filas: dict[str, list[dict]], hoy: date, conc: Concesionario) -> None:
    """panel_ventas_crm: ventas del CRM del mes en curso y del anterior, por tipo y modelo."""
    actual = hoy.replace(day=1)
    anterior = (actual - UN_DIA).replace(day=1)
    cuenta: dict[tuple, int] = {}
    for tipo, m, n_ant, n_act in CASOS_VENTAS_CRM:
        modelos = list(conc.modelos_vo if tipo == "VO" else conc.modelos_vn)
        for mes, n in ((anterior, n_ant), (actual, n_act)):
            clave = (mes, tipo, modelos[m % len(modelos)])   # con pocos modelos, dos casos pueden caer en uno
            cuenta[clave] = cuenta.get(clave, 0) + n
    for (mes, tipo, modelo), n in sorted(cuenta.items()):
        if n:
            filas["panel_ventas_crm"].append({"dia": hoy, "mes": mes, "tipo": tipo, "modelo": modelo, "ventas": n})


def _campana_general(filas: dict[str, list[dict]], hoy: date) -> None:
    """panel_campana_general: VN, conviene (las ventas bajan); VO, no hace falta (pendiente el stock). Textos de
    config/campana_general.yaml (sin importar analitica: el panel no la lleva)."""
    import yaml
    ruta = Path(__file__).resolve().parent.parent / "config" / "campana_general.yaml"
    cfg = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    tx, n = cfg.get("textos") or {}, int((cfg.get("ventas") or {}).get("semanas", 8))
    ultima = hoy - timedelta(days=hoy.weekday() + 7)
    ventas = {"estado": "si", "semanas": n, "caida_pct_umbral": 20.0, "diferencia_minima": 0, "actual": 10,
              "anterior": 18, "cambio_pct": -44.4, "actual_desde": str(ultima - timedelta(weeks=n - 1)),
              "actual_hasta": str(ultima), "anterior_desde": str(ultima - timedelta(weeks=2 * n - 1)),
              "anterior_hasta": str(ultima - timedelta(weeks=n))}
    for tipo, conviene in (("VN", True), ("VO", False)):
        filas["panel_campana_general"].append({
            "dia": hoy, "tipo": tipo, "conviene": conviene,
            "motivos": [{"regla": "ventas", "texto": tx.get("ventas", "").format(semanas=n)}] if conviene else [],
            "pendientes": [] if conviene else [{"regla": "stock", "texto": tx.get("stock_pendiente", "")}],
            "proxima": "marzo-abril",
            "cifras": {"ventas": ventas if conviene else {**ventas, "estado": "no", "actual": 9, "anterior": 9,
                                                          "cambio_pct": 0.0},
                       "stock": {"estado": "pendiente", "motivo": "menos de 30 días de datos"},
                       "temporada": {"estado": "no"}},
            "version": str(cfg.get("version", "ejemplo"))})


# Previsión de ejemplo: (tipo, índice del modelo o None para el tipo, gasto semanal en euros, intercepto,
# pocos datos)
CASOS_PREVISION = (("VN", None, 1200, 0.30, False), ("VN", 0, 450, 0.20, False), ("VN", 1, 250, 0.10, True),
                   ("VO", None, 700, 0.45, False), ("VO", 0, 300, 0.35, False))
JSONB = ("motivos", "columnas", "media", "covarianza", "pendientes", "cifras")


def _prevision(filas: dict[str, list[dict]], hoy: date, conc: Concesionario) -> None:
    """panel_prevision_modelo y panel_prevision_semana: posteriores plausibles y su previsión, simulada igual que
    en el precálculo (analitica/predictiva.py)."""
    from analitica import predictiva as pd
    primera = _lunes(hoy)
    semanas = [primera + timedelta(weeks=j) for j in range(4)]
    regimen = date(hoy.year, 1, 1)
    sd = {"intercepto": 0.25, "gasto": 0.05, "regimen": 1.0, "regimen_gasto": 0.2}
    for tipo, m, gasto, intercepto, pocos in CASOS_PREVISION:
        modelos = list(conc.modelos_vn if tipo == "VN" else conc.modelos_vo)
        modelo = None if m is None else modelos[m % len(modelos)]
        cols = pd.COLUMNAS
        media = [{"intercepto": intercepto, "gasto": 0.62}.get(c, 0.0) for c in cols]
        cov = [[(sd.get(c, 0.1) ** 2 if i == j else 0.0) for j in range(len(cols))] for i, c in enumerate(cols)]
        cita, venta = ((36.0, 84.0), (9.0, 81.0)) if tipo == "VN" else ((40.0, 60.0), (12.0, 88.0))
        semilla = pd.semilla_grupo(1, tipo, modelo)
        post = pd.Posterior(cols, tuple(media), tuple(map(tuple, cov)), 30.0, 2.7, cita, venta)
        n = 8 if pocos else 40
        filas["panel_prevision_modelo"].append({
            "dia": hoy, "tipo": tipo, "modelo": modelo, "columnas": list(cols), "media": media, "covarianza": cov,
            "a": 30.0, "b": 2.7, "cita_a": cita[0], "cita_b": cita[1], "venta_a": venta[0], "venta_b": venta[1],
            "trends": None, "semanas": n, "leads_citas": 30 if pocos else 900, "citas_ventas": 9 if pocos else 250,
            "pocos_datos": pocos, "motivo": "8 semanas con leads; 9 citas con las ventas completas" if pocos else None,
            "ultima_semana": primera - timedelta(weeks=2), "primera_semana": primera,
            "gasto_semanal_cents": gasto * 100, "regimen_desde": regimen, "simulaciones": 2000, "semilla": semilla,
            "intervalo": 0.8, "validada": True, "aviso_gasto": None,
            "validacion": "Validación de ejemplo: error medio de leads 21,4 por semana frente a 33,0 de la referencia."})
        for f in pd.filas_semana(post, semanas, float(gasto), (-50, 0, 50, 100), regimen, 2000, semilla, 0.8):
            filas["panel_prevision_semana"].append({"dia": hoy, "tipo": tipo, "modelo": modelo, **f,
                                                    "modelo_version": "ejemplo", "n": n, "pocos_datos": pocos})


def _lunes(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _completas(semana: date, cargada: date) -> tuple[bool, bool]:
    """Citas y ventas completas con los plazos por defecto (14 y 60 días desde el domingo)."""
    antiguedad = (cargada - (semana + timedelta(days=6))).days
    return antiguedad >= 14, antiguedad >= 60


def _campana_semana(filas: dict[str, list[dict]], fin_meta: date) -> None:
    """panel_campana_semana: las campañas de panel_campana_dia por semana, con los leads de panel_leads_dia.
    Walcu «cargado» el día siguiente a fin_meta."""
    cargada = fin_meta + UN_DIA
    meta: dict[tuple[date, str], dict] = {}
    for f in filas["panel_campana_dia"]:
        m = meta.setdefault((_lunes(f["dia"]), f["campana_id"]), {
            "titulo": f["titulo"], "ambito": f["ambito"], "tipo_campana": f["tipo_campana"], "modelo": f["modelo"],
            "gasto_cents": 0, "impresiones": 0, "clics": 0})
        m["gasto_cents"] += f["gasto_cents"]
        m["impresiones"] += f["impresiones"]
        m["clics"] += f["clics"]
    walcu: dict[tuple[date, str], dict] = defaultdict(lambda: defaultdict(int))
    for f in filas["panel_leads_dia"]:
        if f["campana_id"] is None:
            continue
        w = walcu[(_lunes(f["dia"]), f["campana_id"])]
        for k in ("leads", "citas", "ventas"):
            w[k] += f[k]
            w[f"{k}_{f['tipo'].lower()}"] += f[k]
    for (semana, cid), m in sorted(meta.items()):
        w = walcu.get((semana, cid), defaultdict(int))
        leads = w["leads"]
        fuera, sin_zona = round(leads * 0.2), round(leads * 0.1)
        c_ok, v_ok = _completas(semana, cargada)
        filas["panel_campana_semana"].append({
            "dia": fin_meta, "semana": semana, "campana_id": cid, **m, "leads_meta": round(leads * 1.1),
            "walcu": True, "cruce": "nombre", "citas_completas": c_ok, "ventas_completas": v_ok,
            "leads": leads, "citas": w["citas"], "ventas": w["ventas"],
            **{f"{k}_{t}": w[f"{k}_{t}"] for k in ("leads", "citas", "ventas") for t in ("vn", "vo")},
            "ventas_con_cita": w["ventas"], "ventas_con_cita_vn": w["ventas_vn"], "ventas_con_cita_vo": w["ventas_vo"],
            "leads_cercana": leads - fuera - sin_zona, "leads_fuera": fuera, "leads_sin_zona": sin_zona,
            "num_inexistente": round(leads * 0.08)})
    semana = _lunes(fin_meta) - timedelta(days=7)
    c_ok, v_ok = _completas(semana, cargada)
    filas["panel_campana_semana"].append({
        "dia": fin_meta, "semana": semana, "campana_id": None, "titulo": "(sin campaña)", "ambito": None,
        "tipo_campana": None, "modelo": None, "gasto_cents": 0, "impresiones": 0, "clics": 0, "leads_meta": None,
        "walcu": True, "cruce": "nombre", "citas_completas": c_ok, "ventas_completas": v_ok,
        "leads": 4, "citas": 0, "ventas": 0, "leads_vn": 3, "leads_vo": 1,
        "citas_vn": 0, "citas_vo": 0, "ventas_vn": 0, "ventas_vo": 0, "ventas_con_cita": 0,
        "ventas_con_cita_vn": 0, "ventas_con_cita_vo": 0, "leads_cercana": 3, "leads_fuera": 1,
        "leads_sin_zona": 0, "num_inexistente": 0})


def _referencias(filas: dict[str, list[dict]], fin_meta: date) -> None:
    """panel_referencia_meta: el año ISO anterior completo y el actual hasta la última semana terminada."""
    anio, semana_actual, _ = fin_meta.isocalendar()
    #           tipo: gasto (€), leads Meta, leads, citas, ventas, inexistentes (por semana del año anterior)
    base = {"VN": (440, 53, 44, 4.2, 1.4, 3.5), "VO": (185, 16, 14, 3.2, 1.2, 0.2)}
    for a, semanas, factor in ((anio - 1, 52, 1.0), (anio, max(semana_actual - 1, 1), 1.15)):
        lunes1 = date.fromisocalendar(a, 1, 1)
        # Del año en curso, las 2 últimas semanas sin citas completas y las 9 últimas sin ventas completas
        s_citas = semanas if a < anio else max(semanas - 2, 0)
        s_ventas = semanas if a < anio else max(semanas - 9, 0)
        total = defaultdict(int)
        for tipo, (g, lm, l, c, v, inex) in base.items():
            x = {"gasto_cents": round(g * semanas * factor * 100), "leads_meta": round(lm * semanas * factor),
                 "leads": round(l * semanas * factor), "citas": round(c * semanas * (2 - factor)),
                 "ventas": round(v * semanas * (2 - factor)), "num_inexistente": round(inex * semanas * factor)}
            x["leads_fuera"] = round(x["leads"] * (0.22 if tipo == "VN" else 0.12))
            x["leads_sin_zona"] = round(x["leads"] * 0.1)
            x["leads_cercana"] = x["leads"] - x["leads_fuera"] - x["leads_sin_zona"]
            x.update(semanas_citas=s_citas, gasto_citas_cents=round(g * s_citas * factor * 100),
                     leads_citas=round(l * s_citas * factor), citas_citas=round(c * s_citas * (2 - factor)),
                     semanas_ventas=s_ventas, gasto_ventas_cents=round(g * s_ventas * factor * 100),
                     citas_ventas=round(c * s_ventas * (2 - factor)), ventas_ventas=round(v * s_ventas * (2 - factor)))
            x["ventas_con_cita"], x["ventas_con_cita_ventas"] = x["ventas"], x["ventas_ventas"]
            for k, n in x.items():
                if not k.startswith("semanas"):
                    total[k] += n
            filas["panel_referencia_meta"].append({
                "dia": fin_meta, "anio": a, "tipo": tipo, "desde_semana": lunes1,
                "hasta_semana": lunes1 + timedelta(days=7 * (semanas - 1)), "semanas": semanas, **x})
        filas["panel_referencia_meta"].append({
            "dia": fin_meta, "anio": a, "tipo": "todo", "desde_semana": lunes1,
            "hasta_semana": lunes1 + timedelta(days=7 * (semanas - 1)), "semanas": semanas,
            "semanas_citas": s_citas, "semanas_ventas": s_ventas, **total})



def _google_ads(filas: dict[str, list[dict]], hoy: date) -> None:
    """Google Ads: 18 meses de facturas y leads, los 2 últimos sin madurar, y 3 trimestres de etiquetas."""
    mes = hoy.replace(day=1)
    for i in range(1, 19):
        mes = (mes - UN_DIA).replace(day=1)
        for tipo, euros, leads in (("VN", 3000, 90), ("VO", 1000, 12)):
            filas["panel_gads_mes"].append({
                "dia": hoy - UN_DIA, "mes": mes, "tipo": tipo, "inversion_cents": euros * 100,
                "fuente_inversion": "facturas", "leads": leads + i % 5, "citas": leads // 8, "ventas": leads // 10,
                "num_inexistente": leads // 12, "citas_completas": i > 1, "ventas_completas": i > 2, "madura": i > 2})
    q = hoy.replace(day=1, month=3 * ((hoy.month - 1) // 3) + 1)
    for i in range(3):
        for tipo, base in (("VN", 100), ("VO", 20)):
            for etiqueta, parte in (("google_ads", 6), ("meta", 1), ("sin_etiqueta", 3)):
                n = base * parte // 10
                filas["panel_gads_etiqueta"].append({
                    "dia": hoy - UN_DIA, "trimestre": q, "tipo": tipo, "etiqueta": etiqueta, "leads": n,
                    "citas": n // 5, "ventas": n // 20, "num_inexistente": n // 10, "citas_completas": i > 0})
        q = (q - UN_DIA).replace(day=1)
        q = q.replace(month=3 * ((q.month - 1) // 3) + 1)


def _comparacion_anual(filas: dict[str, list[dict]], hoy: date) -> None:
    """Comparación anual por fechas: año anterior (entero y hasta el mismo día) y año en curso, por canal y tipo."""
    from ingesta import comparacion_anual as ca
    corte = hoy - UN_DIA
    for anio, periodo, desde, hasta in ca.periodos(corte):
        parte = (hasta - desde).days / 365
        semanas = max(1, round((hasta - desde).days / 7))
        for canal, base in (("meta", 1.0), ("google_ads", 0.7)):
            for tipo, euros, leads, negs, ventas in (("VN", 24000, 900, 110, 40), ("VO", 16000, 300, 40, 12),
                                                     ("sin_asignar", 600, 0, 0, 0)):
                if tipo == "sin_asignar" and canal != "meta":
                    continue
                real = tipo != "sin_asignar"
                filas["panel_comparacion_anual"].append({
                    "dia": corte, "anio": anio, "periodo": periodo, "desde": desde, "hasta": hasta, "canal": canal,
                    "tipo": tipo, "gasto_cents": round(euros * base * parte * 100),
                    "fuente_gasto": "api" if canal == "meta" else "facturas",
                    "leads": round(leads * base * parte) if real else None,
                    "negociaciones": round(negs * base * parte) if real else None,
                    "ventas": round(ventas * base * parte) if real else None,
                    "semanas": semanas, "semanas_walcu": semanas, "semanas_negociaciones": semanas})


def _modelos(filas: dict[str, list[dict]], hoy: date, conc: Concesionario) -> None:
    """Modelo a modelo (oferta, demanda y tendencia) y calidad del clic de Google Ads por campaña."""
    semana_fin = hoy - timedelta(days=hoy.weekday() + 1)
    for tipo, modelos in (("VN", conc.modelos_vn), ("VO", conc.modelos_vo)):
        for i, m in enumerate(modelos[:6]):
            ventas = 6 + (i * 5) % 13
            filas["panel_modelo"].append({
                "dia": hoy, "tipo": tipo, "modelo": m, "stock_propio": 3 + (i * 7) % 20, "stock_mercado": 40 + i * 9,
                "precio_propio_cents": (24000 + i * 1500) * 100, "precio_mercado_cents": (24000 + i * 1500 + (i % 3 - 1) * 700) * 100,
                "mercado_dia": hoy - UN_DIA, "ventas_6m": ventas, "leads_4s": 20 + i, "leads_4s_ant": 18 + (i * 3) % 7,
                "leads_anio": 240 + i * 11, "negociaciones_4s": 6 + i % 4, "negociaciones_4s_ant": 5 + (i * 2) % 5,
                "negociaciones_anio": 70 + i, "ventas_4s": 2 + i % 3, "ventas_4s_ant": 2 + (i + 1) % 3,
                "ventas_anio": ventas * 2, "walcu_hasta": semana_fin, "negociaciones_hasta": semana_fin,
                "atencion_4s": 40 + (i * 9) % 25, "atencion_12s": 45, "trends_dia": hoy - timedelta(days=20),
                "dias_propio": 18 + (i * 13) % 70, "dias_propio_cota": i == 2})
    desde = semana_fin - timedelta(days=13 * 7 - 1)
    for tipo, base in (("VN", 900), ("VO", 300)):
        for campana, parte in (("(todas las de Google Ads)", 10), ("Búsqueda marca", 6), ("Performance Max", 3)):
            s = base * parte // 10
            filas["panel_gads_campana"].append({
                "dia": semana_fin, "desde": desde, "hasta": semana_fin, "tipo": tipo, "campana": campana, "sesiones": s,
                "sesiones_interaccion": s * 6 // 10, "tiempo_interaccion": s * 45.0, "eventos_lead": s // 40})


# --------------------------------------------------------------------------- escritura

def borrar(pg: psycopg.Connection) -> int:
    """Quita todas las filas de ejemplo de las tablas del contrato. Devuelve cuántas."""
    total = 0
    with pg.transaction():
        for t in TABLAS:
            total += pg.execute(f"DELETE FROM {t} WHERE origen = %s", (EJEMPLO,)).rowcount
    return total


def cargar(pg: psycopg.Connection, hoy: date, conc: Concesionario) -> dict[str, int]:
    """Sustituye las filas de ejemplo por las del día `hoy`. Las filas reales no se tocan."""
    filas = generar(hoy, conc)
    with pg.transaction():
        for t in TABLAS:
            pg.execute(f"DELETE FROM {t} WHERE origen = %s", (EJEMPLO,))
            if not filas[t]:
                continue
            cols = list(filas[t][0])
            valores = [tuple(Jsonb(f[c]) if c in JSONB else f[c] for c in cols) + (EJEMPLO,) for f in filas[t]]
            with pg.cursor() as cur:
                cur.executemany(f"INSERT INTO {t} ({', '.join(cols)}, origen) VALUES "
                                f"({', '.join(['%s'] * (len(cols) + 1))})", valores)
    return {t: len(f) for t, f in filas.items()}


def main(argv=None, entorno=os.environ) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("orden", choices=("cargar", "borrar"))
    parser.add_argument("--dia", type=date.fromisoformat, help="día de los datos (por defecto, hoy en Madrid)")
    args = parser.parse_args(argv)
    if not permitido(entorno):
        print("No se cargan ni se borran datos de ejemplo: hace falta PANEL_PERMITE_EJEMPLO=1 en el .env.",
              file=sys.stderr)
        return 1
    from ingesta.db import conectar
    from panel.formato import hoy as hoy_madrid
    with conectar(autocommit=True) as pg:
        if args.orden == "borrar":
            print(f"Datos de ejemplo borrados: {borrar(pg)} filas.")
        else:
            cuantas = cargar(pg, args.dia or hoy_madrid(), cargar_concesionario())
            print("Datos de ejemplo cargados (origen = 'ejemplo'):")
            for t, n in cuantas.items():
                print(f"  {t:<28} {n:>6}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
