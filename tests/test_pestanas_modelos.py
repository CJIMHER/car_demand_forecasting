"""Nueva organización del panel (hito 1b, canales-pestanas, parte D): subpestañas de Marketing (Meta, Google Ads y
Tendencia), candidatos para las próximas campañas, Ventas modelo a modelo y calidad del clic de Google Ads."""

from __future__ import annotations

import itertools
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ingesta import concesionario as cc
from ingesta import gads
from ingesta import modelos as im
from panel import ejemplo
from panel import modelos as pm
from panel.app import crear_app
from test_contrato_panel import ETIQUETA, a_real, bloques, personas  # noqa: F401
from test_panel import dentro

HOY = date(2026, 12, 6)
CONFIG_REAL = Path(__file__).resolve().parent.parent / "config" / "concesionario.yaml"      # con la web en pausa


def _app(panel_url, modo_ejemplo=False):
    return crear_app(dsn=panel_url, hoy=lambda: HOY, modo_ejemplo=modo_ejemplo)


def _paneles(html: str) -> dict[str, tuple[bool, str]]:
    """{subpestaña: (oculta, contenido)}."""
    trozos = re.split(r'(<div class="subpestana-panel" data-panel="[a-z_]+"(?: hidden)?>)', html)
    salida = {}
    for cab, cuerpo in zip(trozos[1::2], trozos[2::2]):
        salida[re.search(r'data-panel="([a-z_]+)"', cab).group(1)] = ("hidden" in cab, cuerpo)
    return salida


# ================================================================== subpestañas de Marketing

def test_subpestanas_de_marketing_sin_datos_de_ejemplo(pg, panel_url, personas):  # noqa: F811
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_campana_dia", "panel_campana_semana", "panel_gads_mes", "panel_modelo")
    cl = dentro(_app(panel_url), "marketing")
    html = cl.get("/marketing?tipo=VN").text
    assert 'aria-current="page" data-pestana' not in html            # el atributo va detrás del data-pestana
    assert re.search(r'data-pestana="meta" aria-current="page">Meta<', html)
    p = _paneles(html)
    assert list(p) == ["meta", "google_ads", "tendencia"]
    assert [p[k][0] for k in p] == [False, True, True]                 # solo la activa a la vista
    meta, google, tendencia = (p[k][1] for k in p)
    # Meta: la comparación anual arriba y las referencias por mes del lead debajo
    assert meta.index('data-bloque="anual_meta"') < meta.index('data-bloque="kpis"') < meta.index('data-bloque="referencias"')
    for b in ("campanas", "prevision", "mes", "pasadas", "campana_general"):
        assert f'data-bloque="{b}"' in meta, b
    for b in ("anual_google_ads", "google_ads", "calidad_clic", "trafico"):
        assert f'data-bloque="{b}"' in google and f'data-bloque="{b}"' not in meta, b
    assert google.index('data-bloque="anual_google_ads"') < google.index('data-bloque="google_ads"')
    assert tendencia.index('data-bloque="atencion"') < tendencia.index('data-bloque="candidatos"')
    # Sin el modo ejemplo, ningún bloque enseña datos de ejemplo
    assert ETIQUETA not in html
    for nombre, (origen, trozo) in bloques(html).items():
        assert origen in ("real", ""), nombre
    # La subpestaña viaja en el selector de tipo; un valor desconocido es Meta
    assert 'href="/marketing?tipo=VO&amp;orden=venta&amp;pestana=meta"' in html
    p = _paneles(cl.get("/marketing?tipo=VN&pestana=tendencia").text)
    assert [p[k][0] for k in p] == [True, True, False]
    assert 'href="/marketing?tipo=VO&amp;orden=venta&amp;pestana=tendencia"' in cl.get("/marketing?pestana=tendencia").text
    p = _paneles(cl.get("/marketing?pestana=otra").text)
    assert not p["meta"][0]
    # Con htmx, solo el trozo
    r = cl.get("/marketing?pestana=google_ads", headers={"HX-Request": "true"})
    assert r.text.lstrip().startswith('<div id="marketing"') and not _paneles(r.text)["google_ads"][0]


# ================================================================== candidatos: cada combinación de señales

U = pm.Umbrales(verde_meses=2, ambar_meses=1, verde_max_pct=3, ambar_max_pct=8, baja_pct=10, sube_pct=10,
                demanda_pct=15, demanda_minimo=3)
STOCK = {"verde": (12, 18), "ambar": (6, 18), "rojo": (2, 18), "sin_datos": (None, 18)}     # (unidades, ventas 6 meses)
PRECIO = {"verde": 102, "ambar": 106, "rojo": 115, "sin_datos": None}                       # nuestro frente a 100
TENDENCIA = {"verde": 60, "ambar": 50, "rojo": 40, "sin_datos": None}                       # 4 semanas frente a 50


def _fila(stock, precio, tendencia, modelo="Golf") -> dict:
    f = {c: None for c in im.COLUMNAS}
    f.update(tipo="VN", modelo=modelo, stock_propio=STOCK[stock][0], ventas_6m=STOCK[stock][1],
             precio_propio_cents=None if PRECIO[precio] is None else PRECIO[precio] * 1000,
             precio_mercado_cents=100_000, atencion_4s=TENDENCIA[tendencia],
             atencion_12s=None if TENDENCIA[tendencia] is None else 50)
    return f


@pytest.mark.parametrize("stock, precio, tendencia", list(itertools.product(STOCK, PRECIO, TENDENCIA)))
def test_cada_combinacion_de_senales(stock, precio, tendencia):
    f = _fila(stock, precio, tendencia)
    assert pm.senal_stock(f, U)[0] == stock
    assert pm.senal_precio(f, U)[0] == precio
    assert pm.senal_tendencia(f, U)[0] == tendencia
    assert pm.recomendado(f, U) is (stock == "verde" and precio == "verde" and tendencia in ("verde", "ambar"))


def test_casos_limite_de_las_senales():
    f = _fila("verde", "verde", "ambar")
    f.update(stock_propio=6, ventas_6m=18)                  # 2 meses justos: no es más de 2
    assert pm.senal_stock(f, U)[0] == "ambar" and not pm.recomendado(f, U)
    f.update(stock_propio=4, ventas_6m=0)                   # sin ventas: el stock sobra
    assert pm.senal_stock(f, U)[0] == "verde" and "ninguna venta" in pm.senal_stock(f, U)[1]
    f.update(stock_propio=0, ventas_6m=0)
    assert pm.senal_stock(f, U) == ("rojo", "Sin unidades en nuestro stock publicado.")
    f = _fila("verde", "verde", "verde")
    f["precio_propio_cents"] = 103_000                      # un 3 % por encima: todavía verde
    assert pm.senal_precio(f, U)[0] == "verde" and pm.recomendado(f, U)
    f["atencion_4s"] = 45                                   # un 10 % por debajo: estable, no baja
    assert pm.senal_tendencia(f, U)[0] == "ambar" and pm.recomendado(f, U)


def test_las_frases_no_dicen_umbrales_ni_formulas():
    for stock, precio, tendencia in itertools.product(STOCK, PRECIO, TENDENCIA):
        f = _fila(stock, precio, tendencia)
        for _, texto in (pm.senal_stock(f, U), pm.senal_precio(f, U), pm.senal_tendencia(f, U)):
            assert texto and "%" not in texto and "umbral" not in texto and "÷" not in texto, texto


def test_los_umbrales_salen_de_la_configuracion(tmp_path, monkeypatch):
    u = pm.umbrales()
    assert (u.verde_meses, u.verde_max_pct, u.baja_pct) == (2, 3, 10)
    f = tmp_path / "c.yaml"
    f.write_text("candidatos:\n  stock: {verde_meses: 2}\n", encoding="utf-8")
    monkeypatch.setenv("CDF_CANDIDATOS", str(f))
    with pytest.raises(cc.ErrorConfiguracion, match="candidatos.yaml"):
        pm.umbrales()


def test_candidatos_en_el_panel_ordenados_y_con_la_fecha_de_los_datos(pg, panel_url, personas, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CDF_CONCESIONARIO", str(CONFIG_REAL))
    filas = [_fila("ambar", "verde", "verde", "Polo"), _fila("verde", "verde", "ambar", "Golf"),
             _fila("verde", "rojo", "verde", "Tiguan"), _fila("verde", "verde", "verde", "T-Roc")]
    filas[1].update(stock_propio=30)                         # el recomendado con más cobertura, primero
    for f in filas:
        f["mercado_dia"] = date(2026, 11, 24)
    _insertar_modelos(pg, filas)
    cl = dentro(_app(panel_url), "marketing")
    origen, b = bloques(cl.get("/marketing?tipo=VN&pestana=tendencia").text)["candidatos"]
    assert origen == "real" and ETIQUETA not in b
    orden = re.findall(r'data-modelo="([^"]+)" data-recomendado="(si|no)"', b)
    assert orden == [("Golf", "si"), ("T-Roc", "si"), ("Tiguan", "no"), ("Polo", "no")]
    # La web de la marca está en pausa desde el 25-11 (config/concesionario.yaml): se dice, con su fecha, sin el motivo
    assert "Stock y precios del 24/11/2026: la descarga de la web de la marca está en pausa desde el 25/11/2026." in b
    assert "jurídica" not in b
    assert re.search(r'data-senal="precio" data-color="rojo"', b) and "Recomendado para la próxima campaña" in b


def _insertar_modelos(pg, filas, origen="real", dia=HOY):
    cols = im.COLUMNAS
    for f in filas:
        pg.execute(f"INSERT INTO panel_modelo (dia, origen, {', '.join(cols)}) VALUES (%s, %s, {', '.join(['%s'] * len(cols))})",
                   (dia, origen, *(f.get(c) for c in cols)))


# ================================================================== Ventas: modelo a modelo

def test_ventas_modelo_a_modelo_vn_y_vo_y_los_coches_de_un_modelo(pg, panel_url, personas, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CDF_CONCESIONARIO", str(CONFIG_REAL))
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_precio_vo")
    vo = pg.execute("SELECT modelo, count(*) FROM panel_precio_vo WHERE origen = 'real' GROUP BY 1 ORDER BY 2 DESC").fetchone()[0]
    sin = {c: None for c in im.COLUMNAS}
    _insertar_modelos(pg, [
        {**sin, "tipo": "VN", "modelo": "Golf", "stock_propio": 7, "stock_mercado": 40, "precio_propio_cents": 2_500_000,
         "precio_mercado_cents": 2_600_000, "mercado_dia": date(2026, 11, 24), "leads_4s": 12, "leads_anio": 140,
         "negociaciones_4s": 10, "negociaciones_4s_ant": 5, "negociaciones_anio": 61, "ventas_4s": 3, "ventas_4s_ant": 2,
         "ventas_anio": 30, "walcu_hasta": date(2026, 11, 29), "negociaciones_hasta": date(2026, 11, 29)},
        {**sin, "tipo": "VN", "modelo": "Taigo", "leads_4s": 0, "leads_anio": 3},     # sin Mercado: «—»
        {**sin, "tipo": "VO", "modelo": vo, "stock_propio": 4, "stock_mercado": 30, "mercado_dia": date(2026, 11, 24)}])
    cl = dentro(_app(panel_url), "ventas")
    origen, b = bloques(cl.get("/ventas?tipo=VN").text)["modelos"]
    assert origen == "real" and ETIQUETA not in b and 'data-tipo="VO"' not in b
    golf = re.search(r'<tr data-modelo="Golf"[^>]*>(.*?)</tr>', b, re.S).group(1)
    celdas = re.findall(r'<td data-etiqueta="([^"]+)">([^<]*)</td>', golf)
    assert dict(celdas) == {"Nuestro stock": "7", "Mercado": "40", "Nuestro precio": "25.000 €",
                            "Precio del mercado": "26.000 €", "Frente al mercado": "−4 %", "Leads": "12 / 140",
                            "Negociaciones abiertas": "10 / 61", "Ventas cerradas": "3 / 30", "Tendencia": "sube"}
    taigo = dict(re.findall(r'<td data-etiqueta="([^"]+)">([^<]*)</td>',
                            re.search(r'<tr data-modelo="Taigo"[^>]*>(.*?)</tr>', b, re.S).group(1)))
    assert taigo["Nuestro stock"] == "—" and taigo["Negociaciones abiertas"] == "— / —" and taigo["Leads"] == "0 / 3"
    assert "en pausa desde el 25/11/2026" in b
    # VO: al pulsar un modelo, nuestros coches uno a uno (precio, frente al mercado, días, precio provisional)
    origen, b = bloques(cl.get("/ventas?tipo=VO").text)["modelos"]
    assert f'href="/ventas?tipo=VO&amp;modelo_vo=' in b and "tabla-coches" not in b
    b = bloques(cl.get(f"/ventas?tipo=VO&modelo_vo={vo}").text)["modelos"][1]
    coches = re.search(r'<table class="tabla tabla-movil tabla-coches"[^>]*>(.*?)</table>', b, re.S).group(1)
    n = pg.execute("SELECT count(*) FROM panel_precio_vo WHERE origen = 'real' AND modelo = %s", (vo,)).fetchone()[0]
    assert coches.count('<tr class="precio-') == n and "Frente al mercado" in coches and "Precio provisional" in coches
    todo = bloques(cl.get("/ventas").text)["modelos"][1]
    assert 'data-tipo="VN"' in todo and 'data-tipo="VO"' in todo


def test_ventas_modelo_a_modelo_sin_datos_no_ensena_el_ejemplo(pg, panel_url, personas):  # noqa: F811
    ejemplo.cargar(pg, HOY, cc.cargar())
    a_real(pg, "panel_riesgo_vehiculo")                     # la vista se abre; modelo a modelo, sin filas reales
    origen, b = bloques(dentro(_app(panel_url), "tecnico").get("/ventas").text)["modelos"]
    assert origen == "" and "Sin datos todavía" in b and ETIQUETA not in b


# ================================================================== cálculo de panel_modelo

def test_calculo_de_cada_modelo(pg):
    conc = cc.cargar()
    d = date(2026, 11, 24)
    pg.execute("""INSERT INTO panel_mercado_modelo (dia, tipo, zona, modelo, anuncios, precio_mediano_cents, n_precio,
                  propios) VALUES (%s, 'VN', 'provincia', 'T-Roc', 50, 3000000, 45, 9)""", (d,))
    pg.execute("""INSERT INTO panel_mercado_competidor (dia, tipo, dealer_id, concesionario, es_propio, modelo, acabado,
                  anuncios, n_precio, precio_mediano_cents) VALUES (%s, 'VN', 'ESP00710', 'X', true, 'T-Roc', NULL, 9, 8,
                  2900000)""", (d,))
    from test_walcu_meta_hist import Bucket, csv_walcu
    from ingesta import walcu, walcu_negociaciones as wn
    walcu.cargar_con(pg, csv_walcu("2026-11-16,Facebook,VW [VN][2026] T-Roc noviembre,VN,5,0,0,5,1,0,0",
                                   "2026-11-23,Facebook,VW [VN][2026] T-Roc noviembre,VN,3,0,0,3,0,0,0",
                                   "2026-11-30,Facebook,VW [VN][2026] T-Roc noviembre,VN,9,0,0,9,0,0,0"),  # no ha acabado
                     "w.csv", HOY, subir=Bucket())
    wn.cargar_con(pg, b"semana,fecha,origen,tipo,modelo,n\n2026-11-23,apertura,Facebook,VN,T-Roc,4\n"
                      b"2026-11-23,cierre_vendida,Facebook,VN,T-Roc,2\n2026-10-12,cierre_vendida,Facebook,VN,T-Roc,1\n"
                      b"2026-04-06,cierre_vendida,Facebook,VN,T-Roc,7\n", "n.csv", HOY, subir=Bucket())
    for i in range(20):
        semana = date(2026, 11, 23) - timedelta(days=7 * (19 - i))
        pg.execute("""INSERT INTO gtrends_semana (fecha_descarga, comparacion, modelo, termino, es_modelo, semana, valor,
                      menor_que_1, huella_fichero) VALUES ('2026-11-28', 't-roc-1', 'T-Roc', 'vw t-roc', true, %s, %s,
                      false, 'h')""", (semana, 60 if i >= 16 else 40))
    f = next(x for x in im.calcular(pg, conc, hoy=HOY) if (x["tipo"], x["modelo"]) == ("VN", "T-Roc"))
    assert (f["stock_propio"], f["stock_mercado"], f["precio_propio_cents"], f["precio_mercado_cents"]) == (9, 50, 2900000, 3000000)
    assert (f["leads_4s"], f["leads_anio"], f["walcu_hasta"]) == (8, 8, date(2026, 11, 29))   # sin la semana en curso
    # Año: también la de abril; 6 meses (26 semanas), no
    assert (f["negociaciones_4s"], f["ventas_4s"], f["ventas_anio"], f["ventas_6m"]) == (4, 2, 10, 3)
    assert (float(f["atencion_4s"]), float(f["atencion_12s"]), f["trends_dia"]) == (60, 40, date(2026, 11, 28))
    assert pm.senal_tendencia(f, U)[0] == "verde" and pm.cobertura(f) == pytest.approx(9 / (3 / 6))


# ================================================================== Google Ads: calidad del clic

def test_calidad_del_clic_por_campana(pg, panel_url, personas):  # noqa: F811
    carga = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
    for k in range(15):
        s = date(2026, 11, 23) - timedelta(days=7 * k)
        pg.execute("""INSERT INTO ga4_intencion_carga (run_id, cargado_at, origen, propiedad_id, semana, huella, filas,
                      version_paginas, con_grupos) VALUES (%s, %s, 'p', '1', %s, 'h', 1, 'v', true)""", (f"r{k}", carga, s))
        pg.execute("""INSERT INTO ga4_canal_semana (run_id, semana, tipo, canal, sesiones, sesiones_interaccion,
                      tiempo_interaccion, lead_nuevos) VALUES (%s, %s, 'VN', 'google_ads', 100, 50, 3000, 2)""", (f"r{k}", s))
        for campana, n in (("VN Búsqueda", 90), ("VN Pequeña", 1)):
            pg.execute("""INSERT INTO ga4_gads_campana_semana (run_id, semana, tipo, campana, sesiones, sesiones_interaccion,
                          tiempo_interaccion, lead_nuevos) VALUES (%s, %s, 'VN', %s, %s, %s, %s, 1)""",
                       (f"r{k}", s, campana, n, n // 2, n * 20.0))
    desde, hasta, filas = gads.calidad_clic(pg, gads.cargar_config())
    assert (desde, hasta) == (date(2026, 8, 31), date(2026, 11, 29))            # las 13 últimas semanas
    por = {f[1]: f for f in filas}
    assert por["VN Búsqueda"] == ("VN", "VN Búsqueda", 1170, 585, 23400.0, 13)
    assert por[gads.RESTO][2] == 13 and por[gads.TODAS][2] == 1300              # las pequeñas, juntas
    gads.actualizar(pg)
    origen, b = bloques(dentro(_app(panel_url), "marketing").get("/marketing?pestana=google_ads").text)["calidad_clic"]
    assert origen == "real" and "VN Búsqueda" in b and "(resto de campañas)" in b and ">50 %<" in b
