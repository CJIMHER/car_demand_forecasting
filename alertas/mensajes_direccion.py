"""Mensajes de Telegram para Dirección, pensados para no tener que abrir el panel.

- situacion(): el resumen semanal de los lunes y la respuesta a /resumen (el estado del día);
- cierre(): el cierre del mes que acaba de terminar (día 1);
- puntual(): un aviso de «Hoy hay que decidir» que acaba de pasar a rojo.

Los mismos cálculos que el panel (analitica/direccion.py), solo con datos reales. Plantillas en
config/mensajes_telegram_direccion.yaml (HTML de Telegram); umbrales del semáforo y límite de líneas, en
config/direccion.yaml (telegram). Las cifras se escapan antes de entrar en el HTML.

Reglas de todos los mensajes: la primera línea es la conclusión; VN y VO por separado; cada cifra frente a su objetivo
o presupuesto; el retorno como «cada euro devuelve X €»; cada decisión con quién la lleva; los círculos, solo como
semáforo; el enlace al panel, al final (https://PANEL_DOMINIO/direccion, si hay dominio).
"""

from __future__ import annotations

import html
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from analitica import direccion as ad

TODOS = ("meta", "google_ads", "otros")


def ruta() -> Path:
    return Path(os.environ.get("CDF_MENSAJES_TELEGRAM_DIRECCION",
                               ad.RAIZ / "config" / "mensajes_telegram_direccion.yaml"))


@lru_cache(maxsize=4)
def _mensajes(fichero: str) -> dict:
    return yaml.safe_load(Path(fichero).read_text(encoding="utf-8")) or {}


class Html(str):
    """Un trozo ya en HTML (de una plantilla): no se vuelve a escapar."""


def t(clave: str, **valores) -> Html:
    """Una plantilla con sus huecos rellenos; los valores se escapan para el HTML de Telegram."""
    m = _mensajes(str(ruta()))
    for parte in clave.split("."):
        m = m[parte]
    seguros = {k: v if isinstance(v, Html) else html.escape(str(v)) for k, v in valores.items()}
    return Html(str(m).format(**seguros).strip())


# --------------------------------------------------------------------------- foto del día

@dataclass
class Foto:
    corte: date
    ms: ad.Meses
    par: ad.Parametros
    cfg: ad.Config
    prev: dict[str, ad.Prevision]                   # mes del corte
    avisos: list[ad.Aviso]                          # todos, de más a menos euros
    posteriores: dict = field(default_factory=dict)
    url: str | None = None


def url_panel(entorno: Mapping[str, str]) -> str | None:
    dominio = (entorno.get("PANEL_DOMINIO") or "").strip()
    return f"https://{dominio}{t('pie.ruta')}" if dominio else None


def foto_de(ms: ad.Meses, par: ad.Parametros, cfg: ad.Config, motor=(), stock_vo: dict | None = None,
            posteriores: dict | None = None, url: str | None = None) -> Foto:
    posteriores = posteriores or {}
    mes = ad.primero_de_mes(ms.corte)
    prev = {x: ad.prever(ms, par, x, mes, posteriores.get(x), cfg, ad.mejor_canal(ms, par, x)) for x in ad.TIPOS}
    avisos = ad.avisos(ms, par, cfg, prev, list(motor), stock_vo, {x: x for x in ad.TIPOS})
    return Foto(ms.corte, ms, par, cfg, prev, avisos, posteriores, url)


def foto(pg, entorno: Mapping[str, str] | None = None) -> Foto | None:
    """La foto con los datos reales, o None sin datos de Dirección."""
    from ingesta import direccion as idir
    corte, filas = idir.leer(pg, "real")
    if not filas:
        return None
    cfg = ad.config()
    stock = ad.stock_vo_viejo(pg, "real", int(cfg.avisos["stock_vo"]["dias"]))
    return foto_de(ad.Meses(corte, filas), ad.leer_parametros(pg, cfg), cfg, ad.alertas_motor(pg), stock,
                   {x: ad.posterior_meta(pg, x) for x in ad.TIPOS}, url_panel(os.environ if entorno is None else entorno))


# --------------------------------------------------------------------------- semáforo y formato

def sem_probabilidad(cfg: ad.Config, p: ad.Prevision) -> str:
    if p.metodo_meta == "sin_datos" and p.semanas:
        return "sin_datos"
    if p.probabilidad >= float(cfg.telegram["semaforo"]["ventas_verde_desde"]):
        return "verde"
    return "ambar" if p.probabilidad >= float(cfg.avisos["ventas"]["probabilidad_minima"]) else "rojo"


def sem_mes(cfg: ad.Config, ventas, objetivo) -> str:
    if ventas is None or not objetivo:
        return "sin_datos"
    if ventas >= objetivo:
        return "verde"
    return "ambar" if ventas >= objetivo * float(cfg.telegram["semaforo"]["mes_ambar_desde_pct"]) / 100 else "rojo"


def sem_gasto(cfg: ad.Config, gasto, presupuesto) -> str | None:
    if gasto is None or not presupuesto:
        return None
    if gasto <= presupuesto:
        return "verde"
    return "ambar" if gasto <= presupuesto * (1 + float(cfg.avisos["gasto"]["por_encima_pct"]) / 100) else "rojo"


def sem_roi(cfg: ad.Config, roi) -> str | None:
    if roi is None:
        return None
    if roi * 100 >= float(cfg.telegram["semaforo"]["roi_verde_desde_pct"]):
        return "verde"
    return "ambar" if roi * 100 >= float(cfg.avisos["canal"]["revisar_por_debajo_pct"]) else "rojo"


def circulo(estado: str | None) -> Html:
    return t(f"semaforo.{estado}") if estado in ("verde", "ambar", "rojo") else Html("")


def devuelve(roi) -> str:
    """El retorno como euros que vuelven por cada euro: ROI 1,78 → «2,8 €»."""
    if roi is None:
        return "—"
    return f"{max(0.0, 1 + roi):.1f}".replace(".", ",") + " €"


def mes_nombre(m: date) -> str:
    return _mensajes(str(ruta()))["meses"][m.month - 1]


def _limitar(lineas: list[str], maximo: int) -> str:
    """Como mucho `maximo` líneas; si sobran, se quitan del final pero el pie (la última) se queda."""
    lineas = [x for x in lineas if x is not None]
    if len(lineas) > maximo:
        lineas = lineas[:maximo - 1] + [lineas[-1]]
    return "\n".join(lineas)


def pie(f: Foto) -> Html:
    fecha = f"{f.corte:%d-%m}"
    return t("pie.con_enlace", fecha=fecha, url=f.url) if f.url else t("pie.sin_enlace", fecha=fecha)


def _decisiones(n: int) -> Html:
    return t(f"conclusion.decisiones.{n}") if n in (0, 1) else t("conclusion.decisiones.varias", n=n)


def _sumas_anio(f: Foto, tipo: str) -> tuple[float | None, float | None]:
    """(gasto del año, presupuesto) de los meses cerrados del año, o (None, None) en enero."""
    anio = ad.periodos(f.corte)["anio"]
    if not anio.meses:
        return None, None
    s = ad.sumar(f.ms, f.par, anio.meses, False, tipo, ad.CANALES)
    return ad.gasto_para_presupuesto(s, f.cfg.gasto_base), s.presupuesto


# --------------------------------------------------------------------------- avisos

def texto_aviso(a: ad.Aviso) -> Html:
    d, tipo = a.datos, a.tipo
    canales = {c: t(f"canales.{c}") for c in ad.CANALES}
    if a.clave == "gasto":
        return t("avisos.gasto", tipo=tipo, pct=ad._pct(d["gasto"] / d["presupuesto"] - 1),
                 gasto=ad._euros(d["gasto"]), presupuesto=ad._euros(d["presupuesto"]))
    if a.clave == "ventas":
        partes = []
        if "probabilidad" in d:
            partes.append(t("avisos.ventas_mes", tipo=tipo, probabilidad=ad._pct(d["probabilidad"]),
                            mes=mes_nombre(d["mes"]), previstas=ad._n(d["previstas"]), objetivo=ad._n(d["objetivo"])))
        if "ventas_tres" in d:
            partes.append(t("avisos.ventas_tres_despues" if partes else "avisos.ventas_tres", tipo=tipo,
                            ventas=ad._n(d["ventas_tres"]), objetivo=ad._n(d["objetivo_tres"])))
        return Html(" ".join(partes))
    if a.clave in ("canal_revisar", "canal_parar"):
        return t(f"avisos.{a.clave}", canal=canales[d["canal"]], tipo=tipo, devuelve=devuelve(d["roi"]))
    if a.clave == "gads_sin_citas":
        return t("avisos.gads_sin_citas", tipo=tipo, gasto=ad._euros(d["gasto"]), mes=mes_nombre(d["mes"]))
    if a.clave == "stock_vo":
        return t("avisos.stock_vo", n=ad._n(d["n"]), dias=d["dias"], maximo=ad._n(d["maximo"]))
    return Html(html.escape(a.texto))                     # avisos del motor de alertas: su texto


def _que_hacer(a: ad.Aviso) -> Html:
    return t(f"que_hacer.{'motor' if a.clave.startswith('motor_') else a.clave}")


def linea_aviso(a: ad.Aviso) -> Html:
    return t("avisos.linea", semaforo=circulo("rojo"), texto=texto_aviso(a), que_hacer=_que_hacer(a),
             responsable=t(f"responsables.{a.responsable}"))


# --------------------------------------------------------------------------- mensajes

def conclusion_situacion(f: Foto, n_decisiones: int) -> Html:
    partes = {x: t(f"conclusion.ventas.{sem_probabilidad(f.cfg, f.prev[x])}", tipo=x) for x in ad.TIPOS}
    return t("conclusion.union", vn=partes["VN"], vo=partes["VO"], decisiones=_decisiones(n_decisiones))


def a_decidir(f: Foto) -> list[ad.Aviso]:
    return f.avisos[:int(f.cfg.avisos["maximo"])]


def situacion(f: Foto) -> str:
    """Resumen semanal y respuesta a /resumen: cómo va el mes de cada tipo, el dinero y qué decidir."""
    avisos = a_decidir(f)
    lineas = [conclusion_situacion(f, len(avisos))]
    tres = ad.periodos(f.corte)["tres_meses"].meses
    for x in ad.TIPOS:
        p = f.prev[x]
        lineas.append(t("situacion.ventas", tipo=x, semaforo=circulo(sem_probabilidad(f.cfg, p)),
                        mes=mes_nombre(p.mes), ventas=ad._n(p.ya["ventas"]), objetivo=ad._n(p.objetivo),
                        previstas=ad._n(p.ventas[1]), probabilidad=ad._pct(p.probabilidad)))
        roi = ad.sumar(f.ms, f.par, tres, False, x, ad.CANALES).roi(con_fijo=True)
        gasto, presupuesto = _sumas_anio(f, x)
        if presupuesto is None:
            lineas.append(t("situacion.dinero_sin_anio", semaforo_roi=circulo(sem_roi(f.cfg, roi)),
                            devuelve=devuelve(roi)))
        else:
            lineas.append(t("situacion.dinero", semaforo_gasto=circulo(sem_gasto(f.cfg, gasto, presupuesto)),
                            gasto=ad._euros(gasto), presupuesto=ad._euros(presupuesto),
                            semaforo_roi=circulo(sem_roi(f.cfg, roi)), devuelve=devuelve(roi)))
    if avisos:
        lineas.append(t("situacion.decidir"))
        lineas += [linea_aviso(a) for a in avisos]
    lineas.append(pie(f))
    return _limitar(lineas, f.cfg.maximo_lineas)


def puntual(f: Foto, a: ad.Aviso) -> str:
    """Un aviso que acaba de pasar a rojo, qué hacer y quién, y cómo va cada tipo."""
    lineas = [t("puntual.conclusion", semaforo=circulo("rojo"), texto=texto_aviso(a)),
              t("puntual.que_hacer", que_hacer=_que_hacer(a), responsable=t(f"responsables.{a.responsable}"))]
    for x in ad.TIPOS:
        p = f.prev[x]
        gasto, presupuesto = _sumas_anio(f, x)
        comun = dict(tipo=x, mes=mes_nombre(p.mes), ventas=ad._n(p.ya["ventas"]), objetivo=ad._n(p.objetivo))
        lineas.append(t("puntual.tipo_sin_anio", **comun) if presupuesto is None else
                      t("puntual.tipo", **comun, gasto=ad._euros(gasto), presupuesto=ad._euros(presupuesto)))
    lineas.append(pie(f))
    return _limitar(lineas, f.cfg.maximo_lineas)


@dataclass(frozen=True)
class Juicio:
    """Cómo le ha ido a un canal y tipo en los 3 meses que acaban en el mes que se cierra."""
    tipo: str
    canal: str
    roi: float
    ventas: int
    gasto: float
    estado: str                    # bueno | parar | revisar | normal | sin_juzgar


def ventana(mes: date) -> tuple[date, ...]:
    """Los 3 últimos meses: el que se cierra y los dos anteriores (la misma ventana que el resumen semanal)."""
    antes = ad.mes_anterior(mes)
    return (ad.mes_anterior(antes), antes, mes)


def juzgar(f: Foto, tipo: str, canal: str, meses: tuple[date, ...]) -> Juicio | None:
    """Si funcionó (bueno), si no (parar o revisar) o ni lo uno ni lo otro, siempre con los 3 últimos meses, nunca
    con uno solo. Sin juzgar si tiene pocas ventas (telegram.cierre.ventas_minimas_para_juzgar) y un gasto que no es
    relevante (telegram.cierre.gasto_relevante): con gasto relevante y sin ventas, sí se juzga. «Parar» solo si cada
    euro devuelve menos de lo de avisos.canal.parar_por_debajo_pct (menos de 1 €) y el gasto es relevante; si no,
    «revisar»."""
    s = ad.sumar(f.ms, f.par, meses, False, tipo, (canal,))
    roi = s.roi()
    if roi is None:
        return None
    av, tc = f.cfg.avisos["canal"], f.cfg.telegram["cierre"]
    minimo = int(tc["ventas_minimas_para_juzgar"])
    gasto, ventas = s.gasto or 0.0, s.ventas or 0
    relevante = gasto >= float(tc["gasto_relevante"])
    if ventas <= minimo and not relevante:
        estado = "sin_juzgar"
    elif roi * 100 < float(av["revisar_por_debajo_pct"]):
        estado = "parar" if relevante and roi * 100 < float(av["parar_por_debajo_pct"]) else "revisar"
    elif sem_roi(f.cfg, roi) == "verde" and ventas > minimo:
        estado = "bueno"
    else:
        estado = "normal"
    return Juicio(tipo, canal, roi, ventas, gasto, estado)


def _propuesta(f: Foto, tipo: str, mes: date, juicios: list[Juicio]) -> Html:
    """La propuesta para el mes que empieza, con la misma ventana que lo que funcionó y lo que no: nunca invierte en
    un canal que no funcionó, y dice cuánto devuelve el canal del que habla."""
    resp = f.cfg.telegram["propuestas"]
    r = lambda clave: t(f"responsables.{resp[clave]}")    # noqa: E731
    malos = sorted((j for j in juicios if j.tipo == tipo and j.estado in ("parar", "revisar")), key=lambda j: j.roi)
    por_canal = {j.canal: j for j in juicios if j.tipo == tipo}
    tres = ventana(ad.mes_anterior(mes))
    mejor = ad.mejor_canal(f.ms, f.par, tipo, tres, frozenset(j.canal for j in malos))
    p = ad.prever(f.ms, f.par, tipo, mes, f.posteriores.get(tipo), f.cfg, mejor)
    if p.probabilidad < float(f.cfg.avisos["ventas"]["probabilidad_minima"]):
        j = por_canal.get(p.canal_extra) if p.extra else None
        if j is not None:
            datos = dict(tipo=tipo, extra=ad._euros(p.extra), canal=t(f"canales.{j.canal}"), devuelve=devuelve(j.roi),
                         objetivo=ad._n(p.objetivo))
            if not p.extra_tope:
                return t("cierre.propuesta_invertir", responsable=r("invertir"), **datos)
            return t("cierre.propuesta_invertir_tope", responsable=r("ventas"), **datos)
        return t("cierre.propuesta_ventas", tipo=tipo, probabilidad=ad._pct(p.probabilidad),
                 objetivo=ad._n(p.objetivo), responsable=r("ventas"))
    if malos:
        j = malos[0]
        return t(f"cierre.propuesta_{j.estado}", tipo=tipo, canal=t(f"canales.{j.canal}"), devuelve=devuelve(j.roi),
                 responsable=r("canal"))
    return t("cierre.propuesta_mantener", tipo=tipo, probabilidad=ad._pct(p.probabilidad),
             objetivo=ad._n(p.objetivo), responsable=r("mantener"))


def cierre(f: Foto, hoy: date) -> str | None:
    """Cierre del mes anterior a `hoy`: resultado frente al objetivo, gasto frente al presupuesto, cuánto devolvió cada
    euro por canal ese mes (solo información), qué funcionó y qué no en los 3 últimos meses y la propuesta para el mes
    que empieza, con la misma ventana. None sin datos de ese mes."""
    cfg = f.cfg
    mes = ad.mes_anterior(ad.primero_de_mes(hoy))
    nuevo = ad.primero_de_mes(hoy)
    if f.corte < mes:
        return None
    tres = ventana(mes)
    resultado, bloques, juicios = {}, [], []
    for x in ad.TIPOS:
        todo = ad.sumar(f.ms, f.par, (mes,), False, x, TODOS)
        medios = ad.sumar(f.ms, f.par, (mes,), False, x, ad.CANALES)
        sem = sem_mes(cfg, todo.ventas, todo.objetivo)
        resultado[x] = t(f"cierre.resultado.{sem}", tipo=x, ventas=ad._n(todo.ventas), objetivo=ad._n(todo.objetivo))
        gasto = ad.gasto_para_presupuesto(medios, cfg.gasto_base)
        bloques.append(t("cierre.ventas", tipo=x, semaforo=circulo(sem), ventas=ad._n(todo.ventas),
                         objetivo=ad._n(todo.objetivo), semaforo_gasto=circulo(sem_gasto(cfg, gasto, medios.presupuesto)),
                         gasto=ad._euros(gasto), presupuesto=ad._euros(medios.presupuesto)))
        canales = []
        for c in ad.CANALES:
            roi = ad.sumar(f.ms, f.par, (mes,), False, x, (c,)).roi()
            if roi is not None:           # el dato del mes, sin semáforo: no se juzga por un solo mes
                canales.append(t("cierre.retorno_canal", canal=t(f"canales.{c}"), devuelve=devuelve(roi)))
            j = juzgar(f, x, c, tres)
            if j is not None:
                juicios.append(j)
        if canales:
            bloques.append(t("cierre.retorno", mes=mes_nombre(mes), canales=Html(" · ".join(canales)),
                             total=devuelve(medios.roi(con_fijo=True))))
    buenos = sorted((j for j in juicios if j.estado == "bueno"), key=lambda j: -j.roi)
    malos = sorted((j for j in juicios if j.estado in ("parar", "revisar")), key=lambda j: j.roi)
    lineas = [t("cierre.conclusion", mes=mes_nombre(mes).capitalize(), vn=resultado["VN"], vo=resultado["VO"])]
    if f.corte < ad.fin_de_mes(mes):
        lineas.append(t("cierre.incompleto", fecha=f"{f.corte:%d-%m}"))
    lineas += bloques
    item = lambda j: t("cierre.funciono_item", canal=t(f"canales.{j.canal}"), tipo=j.tipo, devuelve=devuelve(j.roi))  # noqa: E731
    lineas.append(t("cierre.funciono", lista=Html(", ".join(item(j) for j in buenos[:2]))) if buenos else
                  t("cierre.funciono_nada", verde=devuelve(float(cfg.telegram["semaforo"]["roi_verde_desde_pct"]) / 100)))
    lineas.append(t("cierre.no_funciono", lista=Html(", ".join(item(j) for j in malos[:2]))) if malos else
                  t("cierre.no_funciono_nada"))
    lineas.append(t("cierre.propuesta", mes=mes_nombre(nuevo)))
    lineas += [_propuesta(f, x, nuevo, juicios) for x in ad.TIPOS]
    lineas.append(pie(f))
    return _limitar(lineas, cfg.maximo_lineas)
