"""Nueva vista de Dirección (hito 1b, direccion-2): parámetros de negocio con historial, ROI con la tabla de validación,
avisos de «Hoy hay que decidir», previsión con probabilidad e inversión extra, stock por modelo, vendedores, resumen de
los lunes y las cuatro pestañas sin datos de ejemplo. Las pruebas con los ficheros reales de ~/cdf_walcu se saltan
donde no están."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from alertas import resumen_direccion as rd
from analitica import direccion as ad
from ingesta import conectores as cx
from ingesta import direccion as idir
from ingesta import gads_facturas
from ingesta import walcu
from ingesta import walcu_negociaciones as wn
from ingesta import walcu_vendedores as wv
from ingesta.walcu import ErrorWalcu
from panel import direccion_pestanas as dp
from panel import ejemplo
from panel.app import crear_app
from test_comparacion_anual import NEGS, NEGS_CAB, _exportacion_negs
from test_contrato_panel import ETIQUETA, a_real, bloques, personas  # noqa: F401
from test_panel import dentro, token
from test_walcu_meta_hist import Bucket, wa  # noqa: F401

HOY = date(2026, 12, 8)
CORTE = date(2026, 12, 6)
CDF = Path.home() / "cdf_walcu"
CFG = ad.config()
MESES_2026 = [date(2026, m, 1) for m in range(1, 12)]


def _par(*cambios) -> ad.Parametros:
    return ad.Parametros(CFG.iniciales, [{"id": i, "tipo": t, "parametro": p, "valor": v, "desde": d, "usuario": "x",
                                          "cambiado_at": datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)}
                                         for i, (t, p, v, d) in enumerate(cambios)])


def _fila(mes, canal, tipo, gasto=None, citas=0, ventas=0, leads=0, periodo="mes", hasta=None, semanas=4):
    return {"mes": mes, "periodo": periodo, "hasta": hasta or ad.fin_de_mes(mes), "canal": canal, "tipo": tipo,
            "gasto_cents": None if gasto is None else round(gasto * 100), "fuente_gasto": None, "leads": leads,
            "negociaciones": citas, "ventas": ventas, "semanas": semanas, "semanas_walcu": semanas,
            "semanas_negociaciones": semanas}


def _meses(totales: dict, corte=CORTE, extra=()) -> ad.Meses:
    """Los totales de enero a noviembre de 2026 en enero (las cuentas no dependen del reparto) y ceros el resto."""
    filas = []
    for m in MESES_2026 + [date(2026, 12, 1)]:
        for (canal, tipo) in [(c, t) for c in ("meta", "google_ads", "otros") for t in ("VN", "VO")]:
            g, c, v = totales.get((canal, tipo), (None, 0, 0)) if m.month == 1 else (
                (0 if canal != "otros" else None), 0, 0)
            filas.append(_fila(m, canal, tipo, g if canal != "otros" else None, c, v,
                               hasta=corte if m.month == 12 else None))
    sustituir = {(f["mes"], f["periodo"], f["canal"], f["tipo"]): f for f in extra}
    filas = [sustituir.pop((f["mes"], f["periodo"], f["canal"], f["tipo"]), f) for f in filas] + list(sustituir.values())
    return ad.Meses(corte, filas)


# ================================================================== 1. parámetros con historial

def test_parametros_por_mes_con_historial():
    par = _par(("VN", "objetivo_ventas", 10, date(2026, 6, 1)), ("VN", "objetivo_ventas", 12, date(2026, 9, 1)),
               ("VN", "objetivo_ventas", 11, date(2026, 9, 1)))         # mismo mes, después: vale el último
    assert par.valor("objetivo_ventas", "VN", date(2026, 5, 20)) == 8   # antes del primer cambio: el de partida
    assert par.valor("objetivo_ventas", "VN", date(2026, 6, 1)) == 10
    assert par.valor("objetivo_ventas", "VN", date(2026, 8, 31)) == 10
    assert par.valor("objetivo_ventas", "VN", date(2026, 12, 1)) == 11
    assert par.valor("objetivo_ventas", "VO", date(2026, 12, 1)) == 5   # el otro tipo, intacto
    assert [c["valor"] for c in par.historial()] == [11, 12, 10]


def test_valores_iniciales_en_la_configuracion_no_en_el_codigo():
    assert CFG.iniciales[("objetivo_ventas", "VN")] == 8 and CFG.iniciales[("margen", "VO")] == 1545
    assert CFG.iniciales[("coste_fijo", "VN")] == 1483 and CFG.iniciales[("presupuesto", "VO")] == 2500
    raiz = Path(__file__).resolve().parent.parent
    for f in ("analitica/direccion.py", "panel/direccion_pestanas.py", "alertas/resumen_direccion.py",
              "infra/migraciones/versions/0030_direccion.py"):
        texto = (raiz / f).read_text(encoding="utf-8")
        for cifra in ("3300", "1545", "1483", "2500"):
            assert cifra not in texto, (f, cifra)


@pytest.mark.parametrize("texto, valor", [("5.000", 5000), ("1483,5", 1483.5), ("1.483,50", 1483.5), ("15 €", 15),
                                          ("0", 0), ("-5", None), ("abc", None), ("", None), ("1e9", None),
                                          ("99999999", None)])
def test_valores_del_formulario(texto, valor):
    v = ad.leer_valor(texto)
    assert (None if v is None else float(v)) == valor


def test_guardar_solo_lo_que_cambia_desde_este_mes(pg):
    par = ad.leer_parametros(pg)
    valores = {(p, t): ad.leer_valor(str(int(CFG.iniciales[(p, t)]))) for p in ad.PARAMETROS for t in ad.TIPOS}
    assert ad.guardar_parametros(pg, valores, "ana", HOY, par) == []
    valores[("margen", "VN")] = ad.leer_valor("3.500")
    assert ad.guardar_parametros(pg, valores, "ana", HOY, par) == [("margen", "VN")]
    par = ad.leer_parametros(pg)
    assert par.valor("margen", "VN", date(2026, 12, 1)) == 3500
    assert par.valor("margen", "VN", date(2026, 11, 1)) == 3300           # los meses pasados, con su valor
    assert pg.execute("SELECT usuario, desde FROM direccion_parametro").fetchall() == [("ana", date(2026, 12, 1))]
    with pytest.raises(Exception):                                         # solo añadir
        pg.execute("UPDATE direccion_parametro SET valor = 1")


# ================================================================== 2. ROI con la tabla de validación

# Tabla del encargo (2026, de enero a noviembre): ventas, citas, medios y ROI esperado (admite unos puntos)
VALIDACION = {("meta", "VN"): (25_986, 152, 41, 3.79), ("google_ads", "VN"): (41_500, 122, 33, 1.51),
              ("meta", "VO"): (17_232, 75, 14, 0.18), ("google_ads", "VO"): (10_500, 49, 18, 1.48)}
TOTAL = {"VN": (74, 274, 67_486, 1.78), "VO": (32, 124, 27_732, 0.31)}


def test_roi_con_la_tabla_de_validacion():
    ms = _meses({k: (g, c, v) for k, (g, c, v, _) in VALIDACION.items()})
    par = _par()
    anio = ad.periodos(CORTE)["anio"]
    assert anio.meses == tuple(MESES_2026) and ad.periodos(CORTE)["tres_meses"].meses == tuple(MESES_2026[-3:])
    for (canal, tipo), (_, _, _, roi) in VALIDACION.items():
        s = ad.sumar(ms, par, anio.meses, False, tipo, (canal,))
        assert s.roi() == pytest.approx(roi, abs=0.01), (canal, tipo)
    for tipo, (ventas, citas, medios, roi) in TOTAL.items():
        c = ad.cifras(ms, par, anio.meses, False, tipo)
        assert (c.pagado.ventas, c.pagado.citas, round(c.pagado.gasto)) == (ventas, citas, medios)
        assert c.pagado.roi(con_fijo=True) == pytest.approx(roi, abs=0.01), tipo
        assert c.pagado.fijo == pytest.approx(11 * CFG.iniciales[("coste_fijo", tipo)])
    # Coste por venta: medios y completo, frente al margen
    c = ad.cifras(ms, par, anio.meses, False, "VO")
    assert c.coste_venta_medios == pytest.approx(27_732 / 32)
    assert c.coste_venta_completo == pytest.approx((27_732 + 124 * 15 + 11 * 740) / 32)
    assert ad.color_coste(c.coste_venta_completo, 1545, CFG) == "verde"
    assert ad.color_coste(1300, 1545, CFG) == "ambar" and ad.color_coste(1600, 1545, CFG) == "rojo"
    assert ad.color_coste(None, 1545, CFG) == "sin_datos"


def test_cada_mes_con_su_margen_y_el_mes_en_curso_en_proporcion():
    filas = [_fila(date(2026, 1, 1), "meta", "VN", 1000, 0, 1), _fila(date(2026, 2, 1), "meta", "VN", 1000, 0, 1),
             _fila(date(2026, 12, 1), "meta", "VN", 0, 0, 0, hasta=CORTE)]
    par = _par(("VN", "margen", 6000, date(2026, 2, 1)))
    s = ad.sumar(ad.Meses(CORTE, filas), par, (date(2026, 1, 1), date(2026, 2, 1)), False, "VN", ("meta",))
    assert s.ingreso == 3300 + 6000 and s.roi() == pytest.approx((9300 - 2000) / 2000)
    s = ad.sumar(ad.Meses(CORTE, filas), par, (date(2026, 12, 1),), False, "VN", ("meta",))
    assert s.fijo == pytest.approx(1483 * 6 / 31) and s.presupuesto == pytest.approx(5000 * 6 / 31)
    assert s.objetivo == 8                                    # el objetivo del mes, entero
    sin = ad.sumar(ad.Meses(CORTE, []), par, (date(2026, 1, 1),), False, "VN", ("meta",))
    assert sin.gasto is None and sin.roi() is None            # sin datos: «—», no 0


# ================================================================== 3. avisos y su orden por impacto

def _ms_avisos() -> ad.Meses:
    """Lo del encargo: VN con el gasto un 23 % por encima del presupuesto y 85 ventas de 88 (18 de 24 en los 3 últimos
    meses); Meta VO con poco retorno en los 3 últimos meses (4 ventas, 20 citas y 4.700 €). VO ya ha llegado en
    diciembre."""
    tot = {("meta", "VN"): (25_986, 125, 32), ("google_ads", "VN"): (41_500, 104, 24), ("otros", "VN"): (None, 25, 11),
           ("meta", "VO"): (12_532, 55, 10), ("google_ads", "VO"): (10_500, 49, 6), ("otros", "VO"): (None, 20, 11)}
    extra = []
    for m, (citas, ventas) in zip(MESES_2026[-3:], ((7, 2), (7, 1), (6, 1))):
        extra += [_fila(m, "meta", "VN", 0, 9, 3), _fila(m, "google_ads", "VN", 0, 6, 3),
                  _fila(m, "meta", "VO", 4_700 / 3, citas, ventas), _fila(m, "google_ads", "VO", 0, 0, 4),
                  _fila(m, "otros", "VO", None, 0, 1)]
    extra.append(_fila(date(2026, 12, 1), "otros", "VO", None, 0, 5, hasta=CORTE))
    return _meses(tot, extra=extra)


def test_avisos_del_encargo_y_su_orden_por_euros():
    ms = _ms_avisos()
    par = _par()
    per = ad.periodos(CORTE)
    todas = ("meta", "google_ads", "otros")
    assert ad.sumar(ms, par, per["anio"].meses, False, "VN", todas).ventas == 85
    assert ad.sumar(ms, par, per["tres_meses"].meses, False, "VN", todas).ventas == 18
    assert ad.sumar(ms, par, per["anio"].meses, False, "VN", ad.CANALES).gasto == 67_486
    prev = {t: ad.prever(ms, par, t, date(2026, 12, 1), None, CFG, ad.mejor_canal(ms, par, t)) for t in ad.TIPOS}
    assert prev["VO"].probabilidad == 1.0                    # VO ya tiene sus 5 ventas de diciembre
    motor = [{"regla": "meta_c", "clave": "c1", "tipo": "VN", "texto": "Campaña «X» · parar: lead caro."},
             {"regla": "meta_c", "clave": "c2", "tipo": "VN", "texto": "Campaña «Y» · parar: lead caro."},
             {"regla": "fuente_caida", "clave": "vo", "tipo": None, "texto": "No va aquí"}]
    todos = ad.avisos(ms, par, CFG, prev, motor, {"n": 3, "maximo": 140, "fecha": "25-11"}, {"VN": "VN", "VO": "VO"})
    assert [(a.clave, a.tipo) for a in todos][:3] == [("ventas", "VN"), ("gasto", "VN"), ("canal_revisar", "VO")]
    ventas, gasto, canal = todos[:3]
    assert "18 ventas de 24" in ventas.texto and "85 de 88" in ventas.texto and ventas.responsable == "ventas"
    assert ventas.impacto == pytest.approx((24 - 18) * 3300)
    assert "va un 23 % por encima" in gasto.texto and gasto.responsable == "direccion"
    assert gasto.impacto == pytest.approx(67_486 - 55_000)
    assert canal.texto.startswith("Meta VO") and canal.responsable == "marketing"
    assert canal.impacto == pytest.approx(5_000 * 0.5 - (4 * 1545 - 5_000), abs=0.1)
    # Los del motor (sin euros) van detrás, por prioridad: meta_c (1) antes que el stock de VO (2); fuente_caida no está
    assert [a.clave for a in todos if a.impacto is None] == ["motor_meta_c", "stock_vo"]
    assert "(y 1 más)" in next(a for a in todos if a.clave == "motor_meta_c").texto
    assert len(todos) == 5
    for a in todos:                                         # ni fórmulas ni umbrales a la vista
        assert "ROI" not in a.texto and "50 %" not in a.texto and "80 %" not in a.texto


def test_canal_que_pierde_dinero_se_para_y_sin_gasto_no_se_juzga():
    ms = _meses({("meta", "VO"): (0, 0, 0)}, extra=[_fila(m, "meta", "VO", 1000, 10, 0) for m in MESES_2026[-3:]])
    todos = ad.avisos(ms, _par(), CFG, {}, [], None, {"VN": "VN", "VO": "VO"})
    parar = [a for a in todos if a.clave == "canal_parar"]
    assert len(parar) == 1 and "Pararlo o rehacerlo" in parar[0].que_hacer
    ms = _meses({}, extra=[_fila(m, "meta", "VO", 100, 10, 0) for m in MESES_2026[-3:]])    # 300 €: poco gasto
    assert not [a for a in ad.avisos(ms, _par(), CFG, {}, [], None, {"VN": "VN", "VO": "VO"})
                if a.clave.startswith("canal")]


def test_google_ads_sin_citas_el_ultimo_mes():
    ms = _meses({}, extra=[_fila(date(2026, 11, 1), "google_ads", "VN", 3800, 0, 0)])
    a = [x for x in ad.avisos(ms, _par(), CFG, {}, [], None, {"VN": "VN", "VO": "VO"}) if x.clave == "gads_sin_citas"]
    assert len(a) == 1 and "noviembre" in a[0].texto and a[0].impacto == 3800


# ================================================================== 4. previsión, probabilidad e inversión extra

def _ms_prevision(ventas_dic=2):
    extra = []
    for m in MESES_2026[-3:]:
        extra += [_fila(m, "meta", "VN", 2000, 12, 3, leads=30), _fila(m, "google_ads", "VN", 3000, 10, 2, leads=25),
                  _fila(m, "otros", "VN", None, 4, 1, leads=8)]
    extra.append(_fila(date(2026, 12, 1), "meta", "VN", 300, 2, ventas_dic, leads=6, hasta=CORTE))
    return _meses({}, extra=extra)


def test_semanas_que_faltan_del_mes():
    # Diciembre de 2026, con datos hasta el domingo 6: faltan las semanas del 7, 14, 21 y 28 (su jueves es el 31)
    assert ad.semanas_que_faltan(date(2026, 12, 1), CORTE) == [(date(2026, 12, d), 1.0) for d in (7, 14, 21, 28)]
    assert ad.semanas_que_faltan(date(2026, 12, 1), date(2026, 12, 9))[0] == (date(2026, 12, 7), 4 / 7)
    assert len(ad.semanas_que_faltan(date(2027, 1, 1), CORTE)) == 4


def test_probabilidad_de_llegar_e_inversion_extra_con_tope():
    ms = _ms_prevision()
    par = _par()
    mejor = ad.mejor_canal(ms, par, "VN")
    assert mejor[0] == "meta"                                  # el que más rinde en los 3 últimos meses
    assert mejor[1] == pytest.approx((6000 + 36 * 15) / 9)    # coste por venta con las citas
    p = ad.prever(ms, par, "VN", date(2026, 12, 1), None, CFG, mejor)
    assert p.ya["ventas"] == 2 and p.metodo_meta == "media"
    # 18 ventas en 12 semanas = 1,5 por semana; faltan 4 semanas: unas 6 más; con 2 ya, mediana 8 (el objetivo)
    assert p.ventas[0] < p.ventas[1] == 8 < p.ventas[2]
    assert 0.4 < p.probabilidad < 0.7 and p.faltan == 0 and p.extra is None
    # Con un objetivo de 10: faltan 2 ventas, al coste por venta del canal que mejor rinde
    q = ad.prever(ms, _par(("VN", "objetivo_ventas", 10, date(2026, 12, 1))), "VN", date(2026, 12, 1), None, CFG, mejor)
    assert q.probabilidad < p.probabilidad and q.faltan == 2
    assert q.extra == pytest.approx(2 * mejor[1]) and not q.extra_tope
    # Con 20, la inversión que haría falta pasa del doble del presupuesto: se queda en 5.000 € más
    r = ad.prever(ms, _par(("VN", "objetivo_ventas", 20, date(2026, 12, 1))), "VN", date(2026, 12, 1), None, CFG, mejor)
    assert r.probabilidad < 0.01 and r.faltan == 12 and r.extra == 5000 and r.extra_tope
    v = ad.prever(ms, _par(("VN", "objetivo_ventas", 2, date(2026, 12, 1))), "VN", date(2026, 12, 1), None, CFG, mejor)
    assert v.probabilidad == 1.0 and v.faltan == 0 and v.extra is None
    # Mismos datos, misma previsión (semilla fija)
    assert ad.prever(ms, par, "VN", date(2026, 12, 1), None, CFG, mejor) == p
    # El mes siguiente: todas sus semanas por prever
    s = ad.prever(ms, par, "VN", date(2027, 1, 1), None, CFG, mejor)
    assert s.semanas == 4 and s.ya["ventas"] == 0


def test_prevision_con_la_posterior_de_meta(pg):
    from ingesta import concesionario as cc
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_prevision_modelo")
    post = ad.posterior_meta(pg, "VN")
    assert post is not None
    ms = _ms_prevision()
    p = ad.prever(ms, _par(), "VN", date(2026, 12, 1), post, CFG, None)
    assert p.metodo_meta == "modelo" and p.leads[1] > 0 and p.extra is None


# ================================================================== 5. ingesta: meses por canal (y los ficheros reales)

def test_meses_por_canal_con_otros_y_el_mismo_dia_del_anio_anterior():
    m = idir.meses(CORTE)
    assert m[0] == (date(2025, 1, 1), "mes", date(2025, 1, 31))
    assert m[-2] == (date(2026, 12, 1), "mes", CORTE)
    assert m[-1] == (date(2025, 12, 1), "hasta_dia", date(2025, 12, 6))


@pytest.fixture
def carga_7_dic(monkeypatch):
    n = iter(range(10**6))
    monkeypatch.setattr(cx, "ahora", lambda: datetime(2026, 12, 7, 9, tzinfo=timezone.utc) + timedelta(microseconds=next(n)))


def test_con_los_ficheros_reales_de_2026(pg, carga_7_dic):
    ficheros = [CDF / f for f in ("walcu_semanal_2026-12-06_v2.csv", "walcu_negociaciones_semana_2026-12-06_v2.csv",
                                  "gads_facturas_2025_2026.csv")]
    if not all(f.is_file() for f in ficheros):
        pytest.skip("sin los ficheros de ~/cdf_walcu (solo en el Mac)")
    walcu.cargar_con(pg, ficheros[0].read_bytes(), "w.csv", HOY, subir=Bucket())
    wn.cargar_con(pg, ficheros[1].read_bytes(), "n.csv", HOY, subir=Bucket())
    gads_facturas.cargar_con(pg, ficheros[2].read_bytes(), "f.csv", HOY, subir=Bucket())
    corte, filas = idir.leer(pg, "real")
    assert corte == CORTE
    ms, par = ad.Meses(corte, filas), _par()
    per = ad.periodos(corte)
    todas = ("meta", "google_ads", "otros")
    # Lo del encargo: VN 85 ventas de 88 en el año, 18 de 24 en los 3 últimos meses
    a = ad.sumar(ms, par, per["anio"].meses, False, "VN", todas)
    t = ad.sumar(ms, par, per["tres_meses"].meses, False, "VN", todas)
    assert (a.ventas, a.objetivo, t.ventas, t.objetivo) == (85, 88, 18, 24)
    # Google Ads por facturas, como en la tabla; ventas y citas por fechas, con unos puntos de diferencia
    for tipo, (gasto, citas, ventas) in {"VN": (41_500, 122, 33), "VO": (10_500, 49, 18)}.items():
        s = ad.sumar(ms, par, per["anio"].meses, False, tipo, ("google_ads",))
        assert s.gasto == gasto and abs(s.ventas - ventas) <= 2 and abs(s.citas - citas) <= 6, tipo
    for tipo, (citas, ventas) in {"VN": (152, 41), "VO": (75, 14)}.items():
        s = ad.sumar(ms, par, per["anio"].meses, False, tipo, ("meta",))
        assert abs(s.ventas - ventas) <= 2 and abs(s.citas - citas) <= 6, tipo
        assert s.gasto is None                   # sin Meta descargado aquí: «—», no 0


# ================================================================== 6. vendedores: CSV, carga y bloque

def test_csv_de_vendedores_con_las_mismas_exclusiones(tmp_path, capsys, wa):  # noqa: F811
    salida = tmp_path / "walcu_vendedor_semana.csv"
    cab = NEGS_CAB + ["Vendedor"]
    filas = [f + [v] for f, v in zip(NEGS, ("Carmen", "Carmen", "Jorge", "Jorge", "", "Carmen", "Jorge", "Jorge", "Jorge"))]
    assert wa.main(["--negociaciones", _exportacion_negs(tmp_path, cab, filas), "--vendedores", str(salida)]) == 0
    lineas = salida.read_text(encoding="utf-8").splitlines()
    assert lineas[0] == "semana,vendedor,tipo,negociaciones,vendidas"
    assert "2026-10-12,Carmen,VN,3,0" in lineas            # T-Roc, Golf y la web de Cartuja Motor
    assert "2026-11-02,Carmen,VN,0,2" in lineas            # las dos vendidas de Carmen, por su semana de cierre
    assert "2026-10-12,(sin vendedor),VN,1,0" in lineas
    # Jorge: de sus tres de VN, Covey (X2) y el Cupra (X4) quedan fuera; el Ibiza vendido desde otra sede (X3), dentro
    for linea in ("2026-10-12,Jorge,VN,1,0", "2026-11-02,Jorge,VN,0,1", "2026-08-31,Jorge,VO,1,0",
                  "2026-10-12,Jorge,VO,1,0", "2026-11-02,Jorge,VO,0,1"):
        assert linea in lineas, linea
    assert len(lineas) == 9
    texto = "\n".join(lineas)
    for personal in ("Ana", "600111222", "Pérez"):
        assert personal not in texto
    assert "make walcu-vendedores-cargar FICHERO=" in capsys.readouterr().out
    wv.validar(salida.read_bytes())


def test_carga_de_vendedores_y_su_bloque(pg):
    contenido = (b"semana,vendedor,tipo,negociaciones,vendidas\n"
                 b"2026-09-07,Carmen,VN,8,2\n2026-10-05,Carmen,VN,4,2\n2026-10-05,Jorge,VN,10,1\n"
                 b"2026-10-05,Jorge,VO,3,0\n2026-11-30,Jorge,VN,5,0\n")
    with pytest.raises(ErrorWalcu, match="parece"):
        wv.validar(contenido.replace(b"Jorge,VO", b"600123456,VO"))
    wv.cargar_con(pg, contenido, "v.csv", HOY, subir=Bucket())
    dia, filas = idir.leer_vendedores(pg, "real")
    assert dia == date(2026, 12, 6)
    assert {(f["mes"], f["vendedor"], f["tipo"]): (f["negociaciones"], f["vendidas"]) for f in filas}[
        (date(2026, 12, 1), "Jorge", "VN")] == (5, 0)       # la semana del 30-11 es de diciembre (su jueves)
    b = dp.vendedores(pg, "real", "todo")
    vn = b["grupos"][0]
    assert [v["vendedor"] for v in vn["vendedores"]] == ["Carmen", "Jorge"]   # menos citas por venta, primero
    assert vn["vendedores"][0]["tres"] == "3,0" and vn["vendedores"][1]["tres"] == "10,0"
    assert vn["equipo_tres"] == "4,4" and vn["vendedores"][0]["mejor"]          # 22 citas / 5 ventas
    vo = b["grupos"][1]
    assert vo["vendedores"][0]["tres"] == "—" and vo["vendedores"][0]["motivo"] == "sin ventas"


# ================================================================== 7. panel: cuatro pestañas, stock y formulario

def _app(panel_url):
    return crear_app(dsn=panel_url, hoy=lambda: HOY)


def _paneles(html: str) -> dict[str, tuple[bool, str]]:
    trozos = re.split(r'(<div class="subpestana-panel" data-panel="[a-z_]+"(?: hidden)?>)', html)
    return {re.search(r'data-panel="([a-z_]+)"', c).group(1): ("hidden" in c, b) for c, b in zip(trozos[1::2], trozos[2::2])}


def test_cuatro_pestanas_sin_datos_de_ejemplo(pg, panel_url, personas):  # noqa: F811
    from ingesta import concesionario as cc
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_direccion_mes")
    cl = dentro(_app(panel_url), "direccion")
    for pestana in dp.PESTANAS:
        html = cl.get(f"/direccion?tipo=todo&pestana={pestana}").text
        p = _paneles(html)
        assert list(p) == list(dp.PESTANAS)
        assert [k for k, (oculta, _) in p.items() if not oculta] == [pestana]
        assert re.search(rf'data-pestana="{pestana}" aria-current="page"', html)
        assert ETIQUETA not in html                                         # nada de ejemplo
        for nombre, (origen, _) in bloques(html).items():
            assert origen in ("real", ""), nombre
        assert '<meta name="viewport"' in html                              # móvil
    decidir, estad, stock, pred = (p[k][1] for k in dp.PESTANAS)
    assert 'data-bloque="decidir"' in decidir and 'data-bloque="alertas"' in decidir
    assert 'data-bloque="estadisticas"' in estad and 'data-bloque="anual"' in estad
    assert 'data-bloque="parametros"' in estad and 'data-bloque="vendedores"' in estad
    assert "Pendiente de conectar: vendedores de Walcu" in estad
    assert "Pendiente de conectar: stock por modelo" in stock               # panel_modelo sin filas reales
    assert 'data-bloque="prediccion"' in pred and 'data-bloque="ventas_mes"' in pred
    # Tablas de móvil: cada celda dice su columna
    assert 'class="tabla tabla-movil tabla-estadisticas"' in estad and 'data-etiqueta="Este mes' in estad
    # El tipo conserva la pestaña; una desconocida es «Hoy hay que decidir»
    assert 'href="/direccion?tipo=VN&amp;pestana=estadisticas"' in cl.get("/direccion?pestana=estadisticas").text
    assert not _paneles(cl.get("/direccion?pestana=otra").text)["decidir"][0]
    r = cl.get("/direccion?pestana=stock", headers={"HX-Request": "true"})
    assert r.text.lstrip().startswith('<div id="direccion"')
    # El rol técnico ve el detalle de las fórmulas; dirección, no
    assert "ROI canal =" not in estad
    assert "ROI canal =" in dentro(_app(panel_url), "tecnico").get("/direccion?pestana=estadisticas").text


def test_cifras_que_llevan_a_su_detalle(pg, panel_url, personas):  # noqa: F811
    from ingesta import concesionario as cc
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_direccion_mes")
    html = dentro(_app(panel_url), "direccion").get("/direccion?tipo=VN&pestana=estadisticas").text
    assert 'href="/marketing?tipo=VN&amp;pestana=google_ads"' in html and 'href="/ventas?tipo=VN#t-modelos"' in html


def test_stock_por_modelo_con_la_fecha_de_la_competencia(pg, panel_url, personas):  # noqa: F811
    from ingesta import concesionario as cc
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_direccion_mes", "panel_modelo", "panel_precio_vo")
    pg.execute("""INSERT INTO panel_mercado_competidor (dia, tipo, dealer_id, concesionario, es_propio, modelo, acabado,
                  anuncios, n_precio, precio_mediano_cents) VALUES ('2026-11-25', 'VO', 'd1', 'Otro', false, 'Golf',
                  NULL, 3, 3, 2000000)""")
    cl = dentro(_app(panel_url), "direccion")
    stock = _paneles(cl.get("/direccion?tipo=VO&pestana=stock").text)["stock"][1]
    assert "Competencia: datos del 25/11." in stock
    tabla = re.search(r'<table class="tabla tabla-movil tabla-stock-modelo" data-tipo="VO">(.*?)</table>', stock, re.S).group(1)
    dias = [int(x) for x in re.findall(r'data-etiqueta="Días">(?:≥ )?(\d+)<', tabla)]
    assert dias == sorted(dias, reverse=True)                               # por días en stock
    modelo = re.findall(r'<a href="(/direccion\?tipo=VO&amp;pestana=stock&amp;modelo_vo=[^"#]+)', tabla)[0]
    abierto = _paneles(cl.get(modelo.replace("&amp;", "&")).text)["stock"][1]
    assert 'aria-expanded="true"' in abierto and ("tabla-coches" in abierto or "Sin coches de este modelo" in abierto)


def test_formulario_de_parametros_solo_direccion_y_tecnico(pg, panel_url, personas):  # noqa: F811
    from ingesta import concesionario as cc
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_direccion_mes")
    app = _app(panel_url)
    datos = {f"{p}_{t}": str(int(CFG.iniciales[(p, t)])) for p in ad.PARAMETROS for t in ad.TIPOS}
    for rol in ("ventas", "marketing"):
        cl = dentro(app, rol)
        assert cl.get("/direccion").status_code == 403
        assert cl.post("/direccion/parametros", data={**datos, "csrf": token(cl, "/mercado")}).status_code == 403
    cl = dentro(app, "direccion")
    t = token(cl, "/direccion?pestana=estadisticas")
    assert cl.post("/direccion/parametros", data={**datos, "csrf": ""}).status_code == 403
    r = cl.post("/direccion/parametros", data={**datos, "presupuesto_VN": "-5", "csrf": t})
    assert r.status_code == 400 and "Presupuesto de marketing al mes (€), VN" in r.text
    assert pg.execute("SELECT count(*) FROM direccion_parametro").fetchone()[0] == 0
    r = cl.post("/direccion/parametros", data={**datos, "presupuesto_VN": "6.000", "csrf": t})
    assert r.status_code == 200 and "Guardado. Vale desde este mes." in r.text
    assert pg.execute("SELECT tipo, parametro, valor, desde, usuario FROM direccion_parametro").fetchall() == [
        ("VN", "presupuesto", 6000, date(2026, 12, 1), "direccion")]
    assert 'name="presupuesto_VN" value="6.000"' in r.text and "Últimos cambios" in r.text
    assert not _paneles(r.text)["estadisticas"][0]
    tec = dentro(app, "tecnico")
    r = tec.post("/direccion/parametros", data={**datos, "presupuesto_VN": "6.000", "margen_VO": "1600",
                                                 "csrf": token(tec, "/direccion")}, headers={"HX-Request": "true"})
    assert r.status_code == 200 and r.text.lstrip().startswith('<div id="direccion"')
    assert pg.execute("SELECT count(*) FROM direccion_parametro").fetchone()[0] == 2    # solo cambia el margen de VO
    # Con htmx, el error se pinta (un 400 no lo cambiaría htmx) y no se guarda nada
    r = tec.post("/direccion/parametros", data={**datos, "margen_VO": "mucho", "csrf": token(tec, "/direccion")},
                 headers={"HX-Request": "true"})
    assert r.status_code == 200 and "Revisa los valores" in r.text
    assert pg.execute("SELECT count(*) FROM direccion_parametro").fetchone()[0] == 2


def test_vendedores_y_formulario_no_salen_a_otros_roles(pg):
    from ingesta import concesionario as cc
    from panel import contrato
    from panel import direccion
    d = direccion.datos(pg, cc.cargar(), contrato.modos(pg), "todo", HOY, ejemplo=False, rol="ventas")
    assert d["vendedores"] is None and d["parametros"] is None
    d = direccion.datos(pg, cc.cargar(), contrato.modos(pg), "todo", HOY, ejemplo=False, rol="direccion")
    assert d["vendedores"] is not None and d["parametros"] is not None


# ================================================================== 8. resumen de los lunes

class Telegram:
    def __init__(self):
        self.enviados = []

    def __call__(self, texto, chat_id=None):
        self.enviados.append((texto, chat_id))
        return 1


def _cargar_meses(pg, ms: ad.Meses):
    for f in ms.de.values():
        cols = list(idir.COLUMNAS)
        pg.execute(f"INSERT INTO panel_direccion_mes (dia, origen, {', '.join(cols)}) VALUES (%s, 'real', "
                   f"{', '.join(['%s'] * len(cols))})", (ms.corte, *(f[c] for c in cols)))


def test_resumen_de_los_lunes(pg):
    _cargar_meses(pg, _ms_avisos())
    lunes = date(2026, 12, 7)
    tg = Telegram()
    entorno = {"TELEGRAM_CHAT_DIRECCION": "-100dir", "TELEGRAM_CHAT_ID": "-100tec"}
    assert rd.enviar(pg, HOY, enviar_fn=tg, entorno=entorno) == "hoy no es lunes: sin resumen"
    assert rd.enviar(pg, lunes, enviar_fn=tg, entorno=entorno) == "enviado"
    texto, chat = tg.enviados[0]
    lineas = texto.splitlines()
    assert chat == "-100dir" and len(lineas) <= 10
    assert lineas[0] == "Dirección · semana del 07-12"
    assert sum(1 for x in lineas if x.startswith("• ")) == 3                       # los tres avisos
    assert lineas[1].startswith("• VN: ") and lineas[1].endswith("→ Ventas")
    vn = next(x for x in lineas if x.startswith("VN: "))
    for parte in ("ventas del mes 0 de 8", "previsión a fin de mes", "gasto del año 67.486 € de 55.000 €",
                  "retorno de los 3 últimos meses"):
        assert parte in vn, parte
    assert any(x.startswith("VO: ") for x in lineas)
    assert rd.enviar(pg, lunes, enviar_fn=tg, entorno=entorno) == "el resumen de hoy ya se envió"
    assert pg.execute("SELECT que, rol, destino, estado FROM alertas_salida").fetchall() == [
        ("resumen", "direccion", "direccion", "enviado")]
    # Sin chat de Dirección, al del técnico con el destinatario delante
    tg2 = Telegram()
    rd.enviar(pg, lunes, forzar=True, enviar_fn=tg2, entorno={"TELEGRAM_CHAT_ID": "-100tec"})
    assert tg2.enviados[0][0].startswith("[Para dirección] Dirección") and tg2.enviados[0][1] == "-100tec"


def test_resumen_sin_datos_no_envia(pg):
    tg = Telegram()
    assert rd.enviar(pg, date(2026, 12, 7), enviar_fn=tg, entorno={}) == "sin datos de Dirección: sin resumen"
    assert not tg.enviados


def test_el_lunes_va_con_la_tarea_de_alertas():
    raiz = Path(__file__).resolve().parent.parent
    assert "python -m alertas.resumen_direccion" in (raiz / "infra/jobs/tarea.sh").read_text()
    assert "15 9 * * * cdf /app/infra/jobs/tarea.sh alertas" in (raiz / "infra/jobs/crontab").read_text()
