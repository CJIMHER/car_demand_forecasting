"""Las cuatro pestañas de Dirección («Hoy hay que decidir», «Estadísticas», «Stock» y «Predicción»), el bloque de
vendedores y el formulario de los parámetros de negocio.

Los cálculos están en analitica/direccion.py (los mismos que el resumen de los lunes por Telegram); aquí solo se
escriben las cifras. VN y VO siempre por separado. Lo que no tiene datos sale «—» con el motivo, nunca 0 ni datos de
ejemplo (fuera del modo ejemplo explícito, Dirección solo lee filas reales: panel/contrato.py).
"""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote

import psycopg

from analitica import direccion as ad
from ingesta import comparacion_anual as ca
from ingesta import direccion as idir
from ingesta import modelos as im
from ingesta.concesionario import Concesionario
from panel import formato as fmt
from panel import modelos as pm
from panel import negocio as ng
from panel import precio as pr

PESTANAS = ("decidir", "estadisticas", "stock", "prediccion")
ROLES_DIRECCION = frozenset({"direccion", "tecnico"})     # formulario de parámetros y vendedores
G = fmt.GUION


def pestanas(tipo: str, actual: str) -> list[dict]:
    return [{"id": p, "etiqueta": ad.texto(f"pestanas.{p}"), "activa": p == actual, "objetivo": "#direccion",
             "url": f"/direccion?tipo={tipo}&pestana={p}"} for p in PESTANAS]


def _tipos(tipo: str) -> tuple[str, ...]:
    return ("VN", "VO") if tipo == "todo" else (tipo,)


def _pct(x: float | None, signo: bool = False) -> str:
    return G if x is None else fmt.porcentaje(x * 100, 0, signo=signo)


def _eur(x: float | None) -> str:
    return G if x is None else f"{fmt.miles(round(x))} €"


def _contexto(pg, origen: str | None) -> tuple[ad.Meses | None, ad.Parametros, ad.Config]:
    cfg = ad.config()
    par = ad.leer_parametros(pg, cfg)
    corte, filas = idir.leer(pg, origen)
    return (ad.Meses(corte, filas) if filas else None), par, cfg


def _previsiones(ms: ad.Meses, par: ad.Parametros, cfg: ad.Config, pg, tipos=ad.TIPOS) -> dict[str, list]:
    """Del mes del corte y del siguiente, por tipo."""
    salida = {}
    for t in tipos:
        mejor = ad.mejor_canal(ms, par, t)
        post = ad.posterior_meta(pg, t)
        mes = ad.primero_de_mes(ms.corte)
        salida[t] = [ad.prever(ms, par, t, m, post, cfg, mejor) for m in (mes, ad.mes_siguiente(mes))]
    return salida


# --------------------------------------------------------------------------- 1. hoy hay que decidir

def decidir(pg, origen: str | None, origen_precio: str | None, tipo: str) -> dict:
    ms, par, cfg = _contexto(pg, origen)
    if ms is None:
        return ng.bloque(origen, hay=False, motivo=ad.texto("avisos.sin_datos"))
    prev = {t: p[0] for t, p in _previsiones(ms, par, cfg, pg).items()}
    stock = ad.stock_vo_viejo(pg, origen_precio, int(cfg.avisos["stock_vo"]["dias"]))
    todos = ad.avisos(ms, par, cfg, prev, ad.alertas_motor(pg), stock, ng.TIPOS)
    sel = [a for a in todos if a.tipo is None or a.tipo in _tipos(tipo)][:int(cfg.avisos["maximo"])]
    return ng.bloque(origen, avisos=[{
        "clave": a.clave, "tipo": a.tipo, "texto": a.texto, "que_hacer": a.que_hacer,
        "responsable": ad.texto(f"responsables.{a.responsable}"), "rol": a.responsable,
        "impacto": _eur(a.impacto) if a.impacto is not None else None, "enlace": a.enlace} for a in sel],
        ninguno=ad.texto("avisos.ninguno"), corte=fmt.fecha(ms.corte))


# --------------------------------------------------------------------------- 2. estadísticas

def _rotacion(pg, origen: str | None, tipo: str, desde: date, hasta: date) -> float | None:
    if origen is None:
        return None
    v = pg.execute("""SELECT avg(dias_publicado) FROM panel_salidas_stock WHERE origen = %s AND tipo = %s
                      AND dia BETWEEN %s AND %s""", (origen, tipo, desde, hasta)).fetchone()[0]
    return float(v) if v is not None else None


def rotacion_competencia(pg, tipo: str) -> tuple[float | None, date | None]:
    """Días publicados de media de los anuncios de otros concesionarios de la provincia que dejan de verse en 7 días,
    del último día con datos."""
    dia = pg.execute("""SELECT max(dia) FROM panel_mercado_modelo WHERE zona = 'provincia' AND tipo = %s
                        AND salidas_7_otros IS NOT NULL""", (tipo,)).fetchone()[0]
    if dia is None:
        return None, None
    n, suma = pg.execute("""SELECT sum(salidas_7_otros), sum(salidas_7_otros * dias_salida_otros) FROM panel_mercado_modelo
                            WHERE zona = 'provincia' AND tipo = %s AND dia = %s AND dias_salida_otros IS NOT NULL""",
                         (tipo, dia)).fetchone()
    return (float(suma) / n if n else None), dia


def _celda(valor: str, anterior: str, motivo: str | None = None, color: str | None = None,
           enlace: str | None = None) -> dict:
    return {"valor": valor, "anterior": ad.texto("estadisticas.frente", valor=anterior), "motivo": motivo,
            "color": color, "enlace": enlace}


def estadisticas(pg, origen: str | None, origen_salidas: str | None, tipo: str) -> dict:
    ms, par, cfg = _contexto(pg, origen)
    if ms is None:
        return ng.bloque(origen, hay=False)
    per = ad.periodos(ms.corte)
    m = ad.mensajes()["estadisticas"]
    sin = m["sin_dato"]
    columnas = []
    for clave, p in per.items():
        if clave == "mes":
            titulo = m["periodos"]["mes"].format(hasta=fmt.fecha_corta(ms.corte))
        else:
            titulo = m["periodos"][clave].format(meses=ad._meses_texto(p.meses))
        columnas.append({"clave": clave, "titulo": titulo})
    tablas = []
    for t in _tipos(tipo):
        filas = {k: [] for k in m["medidas"]}
        for clave, p in per.items():
            if not p.meses:
                for k in filas:
                    filas[k].append(_celda(G, G, sin["sin_mes"]))
                continue
            act = ad.cifras(ms, par, p.meses, False, t)
            ant = ad.cifras(ms, par, p.anteriores, p.parcial, t)
            mg = ad.margen_medio(par, t, p.meses)
            ref_mk = f"/marketing?tipo={t}"
            for k, canal in (("roi_meta", "meta"), ("roi_google_ads", "google_ads")):
                r = act.canal[canal].roi()
                filas[k].append(_celda(_pct(r), _pct(ant.canal[canal].roi()),
                                       None if r is not None else (sin["sin_datos"] if act.canal[canal].gasto is None
                                                                   else sin["sin_ventas"]),
                                       enlace=f"{ref_mk}&pestana={canal}"))
            r = act.pagado.roi(con_fijo=True)
            filas["roi_total"].append(_celda(_pct(r), _pct(ant.pagado.roi(con_fijo=True)),
                                             None if r is not None else sin["sin_datos"], enlace=f"{ref_mk}&pestana=meta"))
            filas["coste_venta_medios"].append(_celda(_eur(act.coste_venta_medios), _eur(ant.coste_venta_medios),
                                                      None if act.coste_venta_medios is not None else sin["sin_ventas"]))
            cv = act.coste_venta_completo
            filas["coste_venta_completo"].append(_celda(_eur(cv), _eur(ant.coste_venta_completo),
                                                        None if cv is not None else sin["sin_ventas"],
                                                        color=ad.color_coste(cv, mg, cfg)))
            filas["margen"].append(_celda(_eur(mg), _eur(ad.margen_medio(par, t, p.anteriores))))
            filas["coste_cita"].append(_celda(_eur(act.coste_cita), _eur(ant.coste_cita),
                                              None if act.coste_cita is not None else sin["sin_datos"]))
            v = act.todas
            filas["ventas"].append(_celda(f"{fmt.miles(v.ventas)} de {fmt.miles(v.objetivo)}" if v.ventas is not None else G,
                                          fmt.miles(ant.todas.ventas), None if v.ventas is not None else sin["sin_datos"],
                                          enlace=f"/ventas?tipo={t}#t-modelos"))
            g, ga = ad.gasto_para_presupuesto(act.pagado, cfg.gasto_base), ad.gasto_para_presupuesto(ant.pagado, cfg.gasto_base)
            filas["gasto"].append(_celda(f"{_eur(g)} de {_eur(act.pagado.presupuesto)}" if g is not None else G, _eur(ga),
                                         None if g is not None else sin["sin_datos"],
                                         color=None if g is None else ("rojo" if g > act.pagado.presupuesto else None),
                                         enlace=f"{ref_mk}&pestana=meta"))
            desde, hasta = p.meses[0], (ms.corte if p.parcial else ad.fin_de_mes(p.meses[-1]))
            hasta_ant = (ca.mismo_dia(ms.corte, ms.corte.year - 1) if p.parcial else ad.fin_de_mes(p.anteriores[-1]))
            rot = _rotacion(pg, origen_salidas, t, desde, hasta)
            rot_a = _rotacion(pg, origen_salidas, t, p.anteriores[0], hasta_ant)
            filas["rotacion"].append(_celda(f"{fmt.miles(rot)} días" if rot is not None else G,
                                            f"{fmt.miles(rot_a)} días" if rot_a is not None else G,
                                            None if rot is not None else sin["sin_salidas"]))
        comp, dia_c = rotacion_competencia(pg, t)
        tablas.append({"tipo": t, "nombre": ng.TIPOS[t],
                       "filas": [{"clave": k, "nombre": n, "celdas": filas[k]} for k, n in m["medidas"].items()],
                       "competencia": (m["rotacion_competencia"].format(dias=fmt.miles(comp), fecha=fmt.fecha_corta(dia_c))
                                       if comp is not None else m["rotacion_competencia_sin"])})
    return ng.bloque(origen, columnas=columnas, tablas=tablas, nota=m["nota"],
                     nota_tecnica=m["nota_tecnica"].format(ambar=fmt.miles(cfg.ambar_pct), base=cfg.gasto_base),
                     corte=fmt.fecha(ms.corte))


# --------------------------------------------------------------------------- 3. stock por modelo

def stock(pg, origen: str | None, tipo: str, precio: dict | None, modelo_vo: str | None) -> dict:
    dia, filas = im.leer(pg, origen)
    filas = [f for f in filas if f["stock_propio"]]
    if not filas:
        return ng.bloque(origen, hay=False)
    m = ad.mensajes()["stock"]
    precio = precio or {}
    grupos = []
    for t in _tipos(tipo):
        lista = []
        sel = sorted((f for f in filas if f["tipo"] == t),
                     key=lambda f: (f["dias_propio"] is None, -(f["dias_propio"] or 0), f["modelo"]))
        for f in sel:
            c = pm.cobertura(f)
            p = pm.precio_pct(f)
            fila = {"modelo": f["modelo"], "unidades": fmt.miles(f["stock_propio"]),
                    "dias": G if f["dias_propio"] is None else (("≥ " if f["dias_propio_cota"] else "")
                                                                + fmt.miles(f["dias_propio"])),
                    "precio": G if p is None else fmt.porcentaje(p, 0, signo=True),
                    "cobertura": (G if c is None else "sin ventas" if c == float("inf") else fmt.decimal(c, 1)),
                    "motivo_precio": None if p is not None else "sin precio de comparación",
                    "motivo_cobertura": None if c is not None else "sin ventas por fecha cargadas"}
            if t == "VO":
                fila["url"] = f"/direccion?tipo={tipo}&pestana=stock&{pr.PARAMETRO}={quote(f['modelo'], safe='')}#t-dir-stock"
                fila["abierto"] = modelo_vo == f["modelo"]
                elegido = fila["abierto"] and precio.get("modelo") == f["modelo"]
                fila["coches"] = (precio.get("filas") or []) if elegido else []
                fila["sin_coches"] = fila["abierto"] and not fila["coches"]
            lista.append(fila)
        grupos.append({"tipo": t, "nombre": ng.TIPOS[t], "modelos": lista})
    propio = max((f["mercado_dia"] for f in filas if f["mercado_dia"]), default=None)
    comp = pg.execute("SELECT max(dia) FROM panel_mercado_competidor").fetchone()[0]
    return ng.bloque(origen, grupos=grupos, nota=m["nota"].format(propio=fmt.fecha_corta(propio)),
                     competencia=(m["competencia"].format(fecha=fmt.fecha_corta(comp)) if comp else m["sin_competencia"]),
                     pulsar=m["pulsar"] if "VO" in _tipos(tipo) else "")


# --------------------------------------------------------------------------- 4. predicción

def _banda(q: tuple[int, int, int]) -> dict:
    return {"p50": fmt.miles(q[1]), "banda": f"{fmt.miles(q[0])}–{fmt.miles(q[2])}"}


def prediccion(pg, origen: str | None, tipo: str, tecnico: bool = False) -> dict:
    ms, par, cfg = _contexto(pg, origen)
    if ms is None:
        return ng.bloque(origen, hay=False)
    m = ad.mensajes()["prediccion"]
    canales = {"meta": ad.texto("canales.meta"), "google_ads": ad.texto("canales.google_ads")}
    grupos = []
    for t, lista in _previsiones(ms, par, cfg, pg, _tipos(tipo)).items():
        meses = []
        for nombre, p in zip(("actual", "siguiente"), lista):
            faltan = m["falta_una"] if p.faltan == 1 else m["faltan_varias"].format(n=fmt.miles(p.faltan))
            if p.faltan == 0:
                que = m["llega"]
            elif p.extra is None:
                que = m["sin_extra"].format(faltan=faltan)
            else:
                que = m["tope" if p.extra_tope else "faltan"].format(faltan=faltan, extra=_eur(p.extra),
                                                                     canal=canales[p.canal_extra])
            meses.append({"nombre": f"{m['meses'][nombre]} ({ad._mes_texto(p.mes)})", "leads": _banda(p.leads),
                          "citas": _banda(p.citas), "ventas": _banda(p.ventas),
                          "objetivo": fmt.miles(p.objetivo),
                          "probabilidad": m["probabilidad"].format(prob=_pct(p.probabilidad), objetivo=fmt.miles(p.objetivo)),
                          "prob_valor": round(p.probabilidad * 100),
                          "ya": m["ya"].format(ventas=fmt.miles(p.ya["ventas"])) if nombre == "actual" else "",
                          "que_hacer": que, "aviso_extra": m["aviso_extra"] if p.extra else "",
                          "metodo": m["metodo"][p.metodo_meta],
                          "detalle": (f"Semanas por prever: {p.semanas}; coste por venta del canal elegido: "
                                      f"{_eur(p.coste_venta_extra)}; simulaciones: {cfg.simulaciones}; banda "
                                      f"{round(cfg.intervalo * 100)} %.") if tecnico else ""})
        grupos.append({"tipo": t, "nombre": ng.TIPOS[t], "meses": meses})
    return ng.bloque(origen, grupos=grupos, corte=fmt.fecha(ms.corte))


# --------------------------------------------------------------------------- vendedores

def vendedores(pg, origen: str | None, tipo: str) -> dict:
    dia, filas = idir.leer_vendedores(pg, origen)
    if not filas:
        return ng.bloque(origen, hay=False)
    m = ad.mensajes()["vendedores"]
    # Meses cerrados: los anteriores al mes del último día cargado (y ese, si la carga llega a su último día)
    per = ad.periodos(dia + timedelta(days=1))
    tres, anio = per["tres_meses"].meses, per["anio"].meses
    grupos = []
    for t in _tipos(tipo):
        def suma(meses):
            s: dict[str, list[int]] = {}
            for f in filas:
                if f["tipo"] == t and f["mes"] in meses:
                    a = s.setdefault(f["vendedor"], [0, 0])
                    a[0] += f["negociaciones"]
                    a[1] += f["vendidas"]
            return s
        s3, sa = suma(tres), suma(anio)
        def ratio(a):
            return a[0] / a[1] if a and a[1] else None
        def eq(s):
            n, v = sum(a[0] for a in s.values()), sum(a[1] for a in s.values())
            return n / v if v else None
        e3, ea = eq(s3), eq(sa)
        lista = []
        for v in sorted(set(s3) | set(sa)):
            r3, ra = ratio(s3.get(v)), ratio(sa.get(v))
            lista.append({"vendedor": v, "tres": G if r3 is None else fmt.decimal(r3, 1),
                          "anio": G if ra is None else fmt.decimal(ra, 1),
                          "detalle_tres": f"{fmt.miles((s3.get(v) or [0, 0])[0])} / {fmt.miles((s3.get(v) or [0, 0])[1])}",
                          "detalle_anio": f"{fmt.miles((sa.get(v) or [0, 0])[0])} / {fmt.miles((sa.get(v) or [0, 0])[1])}",
                          "mejor": r3 is not None and e3 is not None and r3 < e3,
                          "motivo": m["sin_ventas"] if r3 is None else None, "orden": (r3 is None, r3 or 0, v)})
        lista.sort(key=lambda x: x["orden"])
        grupos.append({"tipo": t, "nombre": ng.TIPOS[t], "vendedores": lista,
                       "equipo_tres": G if e3 is None else fmt.decimal(e3, 1),
                       "equipo_anio": G if ea is None else fmt.decimal(ea, 1)})
    return ng.bloque(origen, grupos=grupos, nota=m["nota"], tres=ad._meses_texto(tres), anio=ad._meses_texto(anio),
                     hasta=fmt.fecha(dia))


# --------------------------------------------------------------------------- formulario de parámetros

def _numero(x: float) -> str:
    """Como se escribe en el formulario: «5.000», «1.483,5»."""
    return fmt.decimal(x, 0 if float(x).is_integer() else 2)


def parametros(pg, hoy: date, mensaje: str | None = None, ok: bool = True) -> dict:
    cfg = ad.config()
    par = ad.leer_parametros(pg, cfg)
    m = ad.mensajes()["parametros"]
    mes = ad.primero_de_mes(hoy)
    campos = [{"parametro": p, "nombre": m["nombres"][p],
               "valores": [{"tipo": t, "nombre": f"{p}_{t}", "valor": _numero(par.valor(p, t, mes))} for t in ad.TIPOS]}
              for p in ad.PARAMETROS]
    historial = [{"cuando": fmt.fecha_hora(c["cambiado_at"]), "usuario": c["usuario"], "tipo": c["tipo"],
                  "parametro": m["nombres"][c["parametro"]], "valor": _numero(float(c["valor"])),
                  "desde": f"{ad._mes_texto(c['desde'])} de {c['desde'].year}"} for c in par.historial()]
    return {"titulo": m["titulo"], "nota": m["nota"], "campos": campos, "historial": historial,
            "historial_titulo": m["historial"], "mensaje": mensaje, "ok": ok}


def guardar(pg, formulario: dict[str, str], usuario: str, hoy: date) -> tuple[bool, str]:
    """Valida todos los campos (números ≥ 0) y anota los que cambian. (hecho, mensaje)."""
    m = ad.mensajes()["parametros"]
    valores, malos = {}, []
    for p in ad.PARAMETROS:
        for t in ad.TIPOS:
            v = ad.leer_valor(formulario.get(f"{p}_{t}", ""))
            if v is None:
                malos.append(f"{m['nombres'][p]}, {t}")
            else:
                valores[(p, t)] = v
    if malos:
        return False, m["error"].format(campos="; ".join(malos))
    cambiados = ad.guardar_parametros(pg, valores, usuario, hoy, ad.leer_parametros(pg))
    return True, m["guardado"] if cambiados else m["sin_cambios"]
