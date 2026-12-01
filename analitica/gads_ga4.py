"""Google Ads en GA4: informe (make gads-ga4-informe) y exportación (make ga4-series-exportar).

No toca la previsión ni el panel: lee las tablas y escribe texto. Protocolo fijado de antemano en
config/google_ads.yaml («informe»), que el informe repite al principio. Para VN y VO:

1. Cuándo hubo Google Ads: por mes, la factura y las sesiones del grupo google_ads (total y por campaña); meses con
   factura y sin sesiones, y al revés; semanas «apagadas».
2. De dónde vienen los leads de la web según GA4, al lado del reparto por etiqueta UTM de Walcu, y qué parte de los
   «sin etiqueta» de Walcu atribuiría GA4 a Google Ads.
3. ¿Google Ads arrastra el orgánico?: correlación de las diferencias semanales de log(1 + x) y episodios de apagado.
4. Calidad del clic por campaña, frente a orgánico y directo, por trimestre.
5. Señales de GA4 para los leads de Walcu atribuidos a Google Ads, con el protocolo de config/ga4_intencion.yaml
   (validación con origen móvil, mejora mínima) y la parcial «sin Meta ni Google Ads».

Una semana sin la carga por grupos de canal no es un 0: no entra (make ga4-series DESDE=…).

Uso:
  python -m analitica.gads_ga4 informe [--hoy AAAA-MM-DD]
  python -m analitica.gads_ga4 exportar
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import psycopg

from analitica import ga4_intencion as gi
from analitica import prevision as pv
from ingesta import concesionario as cc
from ingesta import ga4_grupos as gg
from ingesta import ga4_series as gs
from ingesta import gads
from ingesta.concesionario import ErrorConfiguracion

TIPOS = gads.TIPOS
UNA_SEMANA = timedelta(days=7)
COLUMNAS_CSV = ("semana", "serie", "canal", "campana", "valor")
Serie = dict[date, float]
SENALES = {"sesiones": ("sesiones",), "sesiones_interaccion": ("sesiones_interaccion",),
           "tiempo_interaccion": ("tiempo_interaccion",), "eventos_lead": gs.LEADS}
POCOS = "no hay bastantes apagados para concluir"


# --------------------------------------------------------------------------- protocolo

@dataclass(frozen=True)
class Protocolo:
    apagado_pct: int
    apagado_semanas: int
    mediana_minima: int
    episodio_semanas: int
    episodios_minimos: int
    retardo_maximo: int
    semanas_minimas: int
    sesiones_minimas_campana: int
    version: str


def protocolo(cfg: gads.Config | None = None) -> Protocolo:
    i = (cfg or gads.cargar_config()).informe
    claves = [c for c in Protocolo.__dataclass_fields__ if c != "version"]
    for c in claves:
        minimo = 0 if c in ("retardo_maximo", "mediana_minima") else 1
        if isinstance(i.get(c), bool) or not isinstance(i.get(c), int) or i[c] < minimo:
            raise ErrorConfiguracion(f"config/google_ads.yaml: informe.{c} tiene que ser un entero ≥ {minimo}")
    return Protocolo(**{c: i[c] for c in claves},
                     version=hashlib.sha256(repr(sorted(i.items())).encode()).hexdigest()[:12])


# --------------------------------------------------------------------------- datos

@dataclass
class Datos:
    semanas: list[date]                                          # con la carga por grupos
    grupos: dict[tuple[date, str, str], dict[str, float]]        # (semana, tipo, grupo)
    campanas: dict[tuple[date, str, str], dict[str, float]]      # (semana, tipo, campaña)

    def serie(self, tipo: str, grupos: tuple[str, ...], columnas: tuple[str, ...]) -> Serie:
        return {s: sum(self.grupos.get((s, tipo, g), {}).get(c, 0.0) for g in grupos for c in columnas)
                for s in self.semanas}

    def sesiones_gads(self, tipo: str) -> Serie:
        return self.serie(tipo, (gg.GOOGLE_ADS,), ("sesiones",))


def leer(pg: psycopg.Connection) -> Datos:
    cols = gs.COLUMNAS_GRUPO

    def tabla(vista: str, clave: str) -> dict:
        return {tuple(f[:3]): dict(zip(cols, map(float, f[3:]))) for f in pg.execute(
            f"SELECT semana, tipo, {clave}, {', '.join(cols)} FROM {vista}")}

    semanas = [s for (s,) in pg.execute("SELECT semana FROM ga4_intencion_carga_vigente WHERE con_grupos ORDER BY 1")]
    return Datos(semanas, tabla("ga4_canal_semana_vigente", "canal"), tabla("ga4_gads_campana_semana_vigente", "campana"))


# --------------------------------------------------------------------------- apagados

def apagadas(serie: Serie, p: Protocolo) -> list[date]:
    """Semanas con menos del apagado_pct % de la mediana de las apagado_semanas anteriores (todas conocidas)."""
    salida = []
    for s in sorted(serie):
        previas = [serie.get(s - k * UNA_SEMANA) for k in range(1, p.apagado_semanas + 1)]
        if None in previas:
            continue
        mediana = statistics.median(previas)
        if mediana > 0 and mediana >= p.mediana_minima and serie[s] < mediana * p.apagado_pct / 100:
            salida.append(s)
    return salida


def episodios(semanas: list[date], p: Protocolo) -> list[date]:
    """Primera semana de cada apagado, sin otra apagada en las episodio_semanas anteriores (el «antes» va limpio)."""
    todas = set(semanas)
    return [s for s in semanas if not any(s - k * UNA_SEMANA in todas for k in range(1, p.episodio_semanas + 1))]


def cambios(inicios: list[date], objetivo: Serie, p: Protocolo) -> list[float]:
    """Cambio relativo de la media de las semanas siguientes frente a la de las anteriores, por episodio con las dos
    ventanas conocidas y algo antes."""
    salida = []
    for s in inicios:
        antes = [objetivo.get(s - k * UNA_SEMANA) for k in range(1, p.episodio_semanas + 1)]
        despues = [objetivo.get(s + k * UNA_SEMANA) for k in range(p.episodio_semanas)]
        if None in antes or None in despues or not sum(antes):
            continue
        salida.append(sum(despues) / sum(antes) - 1)
    return salida


# --------------------------------------------------------------------------- informe

def _n(x: float | None, dec: int = 0) -> str:
    return "—" if x is None else f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _parte(a: float, b: float) -> str:
    return "—" if not b else _n(100 * a / b) + " %"


def _trim(q: date) -> str:
    return f"{q.year}-T{(q.month + 2) // 3}"


def _cuando(w, pg, d: Datos, p: Protocolo, off: dict[str, list[date]]) -> None:
    inv = gads.inversion(pg)
    # Un mes solo se juzga con todas sus semanas cargadas y, en «sin factura», entre la primera y la última factura
    completos = {m for m in map(gads.mes_de, d.semanas) if all(s in set(d.semanas) for s in gads.semanas_de(m))}
    meses = sorted(completos | {m for m, _ in inv})
    facturas = sorted({m for m, _ in inv})
    for t in TIPOS:
        w("")
        w(f"1. Cuándo hubo Google Ads · {t} (sesiones por la página de destino; «sin tipo»: no dice si es VN o VO)")
        w(f"  {'mes':<9}{'factura':>10}{'sesiones':>10}{'sin tipo':>10}  campañas (sesiones) y marca")
        for m in meses:
            semanas = gads.semanas_de(m)
            cents = inv.get((m, t), (0, ""))[0]
            ses, sin = (sum(d.grupos.get((s, x, gg.GOOGLE_ADS), {}).get("sesiones", 0) for s in semanas)
                        for x in (t, "sin_tipo"))
            por: dict[str, float] = defaultdict(float)
            for (s, tt, c), v in d.campanas.items():
                if tt == t and s in semanas and v["sesiones"]:
                    por[c] += v["sesiones"]
            marca = ""
            if m not in completos:
                marca = " ¡sin todas las semanas de GA4 cargadas!"
            elif cents and not ses:
                marca = " ¡FACTURA SIN SESIONES!"
            elif ses and not cents and facturas and facturas[0] <= m <= facturas[-1]:
                marca = " ¡SESIONES SIN FACTURA!"
            w(f"  {m:%m-%Y}  {_n(cents / 100)+' €':>10}{_n(ses):>10}{_n(sin):>10}  "
              + ", ".join(f"{c} ({_n(x)})" for c, x in sorted(por.items(), key=lambda k: (-k[1], k[0]))) + marca)
        w(f"  Semanas apagadas ({len(off[t])}): " + (", ".join(f"{s:%d-%m-%Y}" for s in off[t]) or "ninguna"))


def _de_donde(w, pg, d: Datos) -> None:
    etiquetas = gads.etiquetas_semana(pg)
    for t in TIPOS:
        w("")
        w(f"2. De dónde vienen los leads de la web · {t} · eventos de lead de GA4 por grupo y etiqueta UTM de Walcu")
        w(f"  {'trim.':<9}{'eventos':>8}" + "".join(f"{g:>17}" for g in gg.TODOS)
          + f"  | {'leads':>6}" + "".join(f"{e:>14}" for e in gads.ETIQUETAS) + "  | sin etiqueta que GA4 ve de Google Ads")
        por_q = {gads.trimestre_de(s) for s in d.semanas} | {gads.trimestre_de(s) for s, _ in etiquetas}
        for q in sorted(por_q):
            # Solo las semanas que están en las dos fuentes: si no, se compararían periodos distintos
            semanas = [s for s in d.semanas if gads.trimestre_de(s) == q]
            con_walcu = [s for s in semanas if (s, t) in etiquetas]

            def eventos(g: str, columnas=gs.LEADS, de=semanas) -> float:
                return sum(d.grupos.get((s, t, g), {}).get(c, 0) for s in de for c in columnas)
            tot = sum(eventos(g) for g in gg.TODOS)
            et = {e: sum(etiquetas[(s, t)].get(e, {}).get("leads", 0) for s in con_walcu) for e in gads.ETIQUETAS}
            leads = sum(et.values())
            estimada = " / ".join(_estimar(eventos, columnas, con_walcu, et) for columnas in
                                  (gs.LEADS, ("lead_nuevos", "lead_segunda_mano")))
            w(f"  {_trim(q):<9}{_n(tot):>8}" + "".join(f"{_parte(eventos(g), tot):>17}" for g in gg.TODOS)
              + f"  | {_n(leads):>6}" + "".join(f"{_parte(et[e], leads):>14}" for e in gads.ETIQUETAS) + f"  | {estimada}")
    w("")
    w("  Última columna: parte de los «sin etiqueta» que sobra si Google Ads pesara en los leads de Walcu lo que pesa en")
    w("  los eventos de GA4 (que reconoce el clic por el gclid, aunque no lleve UTM), entre 0 y 100 %: con los cuatro")
    w("  eventos de lead / solo con «Lead - Nuevos» y «Lead - Segunda mano». Es una estimación: un evento no es un lead de")
    w("  Walcu (hay llamadas, formularios repetidos y navegadores que GA4 no ve). Solo semanas con las dos fuentes.")


def _estimar(eventos, columnas, semanas, et: dict[str, int]) -> str:
    tot = sum(eventos(g, columnas, semanas) for g in gg.TODOS)
    if not tot or not et["sin_etiqueta"]:
        return "—"
    esperados = sum(et.values()) * eventos(gg.GOOGLE_ADS, columnas, semanas) / tot
    return _parte(min(max(esperados - et["google_ads"], 0), et["sin_etiqueta"]), et["sin_etiqueta"])


def _correlacion(w, nombre: str, cs: list[gi.Correlacion], etiqueta_parcial: str = "sin Meta") -> None:
    if not cs:
        w(f"  {nombre}: sin datos")
        return
    for texto, parcial in (("tal cual", False), (etiqueta_parcial, True)):
        w(f"  {nombre if not parcial else '':<46} {texto:<24} " + " ".join(
            f"{gi._r(c.r_parcial if parcial else c.r, c.distinta(parcial)):>6}" for c in cs)
          + f"  {max(c.n_parcial if parcial else c.n for c in cs)}")


def _arrastra(w, d: Datos, p: Protocolo, off, sin_et: dict[str, Serie], gasto: dict[str, Serie]) -> None:
    for t in TIPOS:
        objetivos = (("sesiones de orgánico de Google y directo",
                      d.serie(t, ("organico_google", "directo"), ("sesiones",))),
                     ("leads de Walcu sin etiqueta", sin_et[t]))
        w("")
        w(f"3. ¿Google Ads arrastra el orgánico? · {t} · sesiones de google_ads de la semana t−k")
        w(f"  {'objetivo (semana t)':<46} {'':<24} " + " ".join(f"{'k=' + str(k):>6}" for k in range(p.retardo_maximo + 1))
          + "   n")
        for nombre, obj in objetivos:
            _correlacion(w, nombre, gi.correlaciones(d.sesiones_gads(t), obj, gasto[t], p.retardo_maximo,
                                                     p.semanas_minimas))
        inicios = episodios(off[t], p)
        w(f"  Episodios de apagado: {len(inicios)}" + (": " + ", ".join(f"{s:%d-%m-%Y}" for s in inicios) if inicios
                                                        else ""))
        for nombre, obj in objetivos:
            c = cambios(inicios, obj, p)
            if len(c) < p.episodios_minimos:
                w(f"    {nombre}: {POCOS} ({len(c)} con datos; hacen falta {p.episodios_minimos})")
            else:
                w(f"    {nombre}: cambio medio {gi._pct(sum(c) / len(c))} en las {p.episodio_semanas} semanas siguientes "
                  f"frente a las {p.episodio_semanas} anteriores (por episodio: {', '.join(map(gi._pct, c))})")


def _calidad(w, d: Datos, p: Protocolo) -> None:
    for t in TIPOS:
        w("")
        w(f"4. Calidad del clic · {t} · por trimestre")
        w(f"  {'trim.':<9}{'campaña o grupo':<42}{'sesiones':>9}{'con interacción':>17}{'s por sesión':>14}"
          f"{'ev. lead / 100 ses.':>21}")
        sumas: dict[tuple[date, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for prefijo, datos in (("", d.campanas), ("= ", d.grupos)):
            for (s, tt, clave), v in datos.items():
                if tt == t and (not prefijo or clave in (gg.GOOGLE_ADS, "organico_google", "directo")):
                    for c, x in v.items():
                        sumas[(gads.trimestre_de(s), prefijo + clave)][c] += x
        for q in sorted({q for q, _ in sumas}):
            filas: dict[str, dict[str, float]] = {}
            for (qq, clave), v in sumas.items():
                if qq != q:
                    continue
                pequena = not clave.startswith("= ") and v["sesiones"] < p.sesiones_minimas_campana
                destino = filas.setdefault("(resto de campañas)" if pequena else clave, defaultdict(float))
                for c, x in v.items():
                    destino[c] += x
            for clave, v in sorted(filas.items(), key=lambda f: (f[0].startswith("= "), -f[1]["sesiones"])):
                ses = v["sesiones"]
                w(f"  {_trim(q):<9}{clave[:40]:<42}{_n(ses):>9}{_parte(v['sesiones_interaccion'], ses):>17}"
                  f"{_n(v['tiempo_interaccion'] / ses if ses else None):>14}"
                  f"{_n(100 * sum(v[c] for c in gs.LEADS) / ses if ses else None, 1):>21}")


def leads_gads(pg: psycopg.Connection, conc: cc.Concesionario) -> dict[str, Serie]:
    """Leads de Walcu atribuidos a Google Ads, por tipo, en las semanas con la carga hecha después de acabar."""
    completas = {s for s, dia in gads.cargadas(pg).items() if s + timedelta(days=6) < dia}
    leads = gads.leads_semana(pg, conc)
    return {t: {s: float(leads.get((s, t), {}).get("leads", 0)) for s in completas} for t in TIPOS}


def _senales(pg, d: Datos, p_int: gi.Protocolo) -> list[tuple[str, str, dict[str, Serie]]]:
    """(señal, canal, {tipo: serie}): las del protocolo del 26-11 en sus canales y las nuevas por grupo de canal. Cada
    una desde su primera semana con datos."""
    antiguas, primera = gi.leer_senales(pg, p_int)
    salida = [(s, g, {t: gi._desde_primera(antiguas[(t, s, g)], primera.get(s)) for t in TIPOS})
              for s in p_int.senales for g in p_int.grupos_canal]
    for s, columnas in SENALES.items():
        for g in gg.TODOS:
            series = {t: d.serie(t, (g,), columnas) for t in TIPOS}
            con = [x for serie in series.values() for x, v in serie.items() if v > 0]
            salida.append((s, g, {t: gi._desde_primera(x, min(con, default=None)) for t, x in series.items()}))
    return salida


def _objetivo_gads(w, pg, d: Datos, conc, gasto: dict[str, Serie]) -> None:
    p = gi.protocolo()
    objetivo = leads_gads(pg, conc)
    senales = _senales(pg, d, p)
    for t in TIPOS:
        w("")
        w(f"5. Señales para los leads de Walcu de Google Ads · {t} · correlación (la señal de la semana t−k)")
        w(f"  {'señal · canal':<46} {'':<24} " + " ".join(f"{'k=' + str(k):>6}" for k in range(p.retardo_maximo + 1))
          + "   n")
        for senal, canal, series in senales:
            if any(series[t].values()):
                _correlacion(w, f"{senal} · {canal}", gi.correlaciones(
                    series[t], objetivo[t], gasto[t], p.retardo_maximo, p.semanas_minimas, (d.sesiones_gads(t),)),
                    "sin Meta ni Google Ads")
        w("")
        w(f"5b. Validación con origen móvil · {t} · frente a la media de {p.fm_ventana} semanas (PASA: baja el error al "
          f"menos un {gi._pct(p.mejora_minima).lstrip('+')})")
        pasan, probadas = [], 0
        for senal, canal, series in senales:
            v = (gi.validar_simple(series[t], objetivo[t], p.fm_origenes, p.fm_horizonte, p.fm_ventana, 0,
                                   p.semanas_minimas) if any(series[t].values()) else None)
            if v is None:
                w(f"  {senal + ' · ' + canal:<46} NO PASA (sin datos bastantes)")
                continue
            probadas += 1
            pasa = v.pasa(p.mejora_minima)
            pasan += [f"{senal} ({canal})"] if pasa else []
            w(f"  {senal + ' · ' + canal:<46} n {v.n:>4}  referencia {_n(v.mae_referencia, 2):>7}  con la señal "
              f"{_n(v.mae_modelo, 2):>7} ({gi._pct(v.mejora)})  {'PASA' if pasa else 'NO PASA'}")
        w(f"  {t} · PASAN {len(pasan)} de {probadas}: " + ("; ".join(pasan) or "ninguna")
          + ". Con tantas pruebas, alguna puede pasar por azar.")


def informe(pg: psycopg.Connection, hoy: date, cfg: gads.Config | None = None) -> str:
    p = protocolo(cfg)
    conc = cc.cargar()
    L: list[str] = []
    w = L.append
    w(f"Google Ads en GA4: análisis del {hoy:%d/%m/%Y}")
    w("=" * 78)
    w(f"Protocolo fijado de antemano (config/google_ads.yaml, informe; versión {p.version}):")
    w(f"  apagada: sesiones de google_ads por debajo del {p.apagado_pct} % de su mediana de las {p.apagado_semanas} "
      f"semanas anteriores (mediana ≥ {p.mediana_minima});")
    w(f"  episodio: {p.episodio_semanas} semanas frente a las {p.episodio_semanas} anteriores; con menos de "
      f"{p.episodios_minimos}, no se concluye;")
    w(f"  retardos de 0 a {p.retardo_maximo}; series en diferencias semanales de log(1 + x); «sin Meta»: parcial quitando "
      "el gasto de Meta")
    w("  de las semanas t y t−k; * = distinta de 0 (|r| > 1,96/√n); con menos de "
      f"{p.semanas_minimas} semanas en común, «—»;")
    w(f"  señales (punto 5): el protocolo de config/ga4_intencion.yaml (versión {gi.protocolo().version}).")
    w("  Solo el dominio de la marca. Meses y trimestres: cada semana, en los de su jueves.")
    d = leer(pg)
    if not d.semanas:
        w("\nSin semanas de GA4 por grupo de canal: make ga4-series DESDE=… antes del informe.")
        return "\n".join(L) + "\n"
    w(f"  GA4 por grupo de canal: {d.semanas[0]:%d/%m/%Y} a {d.semanas[-1]:%d/%m/%Y} ({len(d.semanas)} semanas).")
    gasto = gi.gasto_meta(pg, pv.leer(pg, hoy, pv.cargar_config()))
    completas = {s for s, dia in gads.cargadas(pg).items() if s + timedelta(days=6) < dia}
    sin_et = {t: {s: v for (s, tt), v in gads.sin_etiqueta_semana(pg, conc).items() if tt == t and s in completas}
              for t in TIPOS}
    off = {t: apagadas(d.sesiones_gads(t), p) for t in TIPOS}
    _cuando(w, pg, d, p, off)
    _de_donde(w, pg, d)
    _arrastra(w, d, p, off, sin_et, gasto)
    _calidad(w, d, p)
    _objetivo_gads(w, pg, d, conc, gasto)
    w("")
    w("Lectura: una correlación no es una causa; los apagados son lo más parecido a un experimento. Nada de esto cambia")
    w("la previsión, el panel ni las alertas.")
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------- exportación

def exportar(pg: psycopg.Connection) -> str:
    """CSV agregado con COLUMNAS_CSV. serie: «sesiones_VN»…; canal: los antiguos (todos, organico_directo, pagado) y los
    grupos; campana: solo en google_ads por campaña (vacía: el grupo entero)."""
    d = leer(pg)
    filas: list[tuple] = []
    for clave, datos in (("canal", d.grupos), ("campana", d.campanas)):
        for (s, t, k), v in datos.items():
            canal, campana = (k, "") if clave == "canal" else (gg.GOOGLE_ADS, k)
            filas += [(s, f"{c}_{t}", canal, campana, x) for c, x in v.items() if x]
    for (t, senal, canal), serie in gi.leer_senales(pg, gi.protocolo())[0].items():
        filas += [(s, f"{senal}_{t}", canal, "", x) for s, x in serie.items() if x]
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(COLUMNAS_CSV)
    w.writerows((s.isoformat(), serie, canal, campana, f"{x:.3f}".rstrip("0").rstrip("."))
                for s, serie, canal, campana, x in sorted(filas))
    return salida.getvalue()


def main(argv=None) -> int:
    from ingesta.db import conectar
    from ingesta.scrapers_vw import hoy_madrid
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("orden", choices=("informe", "exportar"))
    parser.add_argument("--hoy", type=date.fromisoformat, help="día del análisis (por defecto, hoy)")
    args = parser.parse_args(argv)
    with conectar(autocommit=True) as pg:
        sys.stdout.write(informe(pg, args.hoy or hoy_madrid()) if args.orden == "informe" else exportar(pg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
