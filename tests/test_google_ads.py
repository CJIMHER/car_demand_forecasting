"""Google Ads: facturas, etiqueta UTM de los leads de la web, regla de atribución, referencias por año, panel, grupos de
canal de GA4, informe y exportación.

Con los ficheros reales de ~/cdf_walcu (nunca en el repositorio) se validan las cifras del encargo; donde no están
(el servidor), esas pruebas se saltan y quedan las sintéticas.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from analitica import gads_ga4 as ag
from analitica import ga4_intencion as gi
from ingesta import concesionario as cc
from ingesta import ga4_grupos as gg
from ingesta import ga4_paginas as gp
from ingesta import ga4_series as gs
from ingesta import gads, gads_facturas, walcu, walcu_etiqueta
from ingesta import referencias_meta as ref
from ingesta.canales import cargar as cargar_canales
from ingesta.walcu import ErrorWalcu
from panel import contrato, ejemplo
from panel.app import crear_app
from test_contrato_panel import ETIQUETA, VISTAS, bloques, personas  # noqa: F401
from test_panel import FICTICIO, dentro
from test_walcu_meta_hist import EXPORTACION, _leads, wa  # noqa: F401

HOY = date(2026, 12, 1)
REALES = Path.home() / "cdf_walcu"
con_reales = pytest.mark.skipif(not (REALES / "gads_facturas_2025_2026.csv").is_file(), reason="sin ~/cdf_walcu")
LUNES = timedelta(days=7)


def _nada(carpeta, destino):
    pass


def _facturas(*filas, cab="fecha_factura,tipo,importe,campana") -> bytes:
    return "\n".join([cab, *filas]).encode()


def _etiquetas(*filas) -> bytes:
    return "\n".join([",".join(walcu_etiqueta.COLUMNAS), *filas]).encode()


def _cargar_facturas(pg, *filas):
    return gads_facturas.cargar_con(pg, _facturas(*filas), "f.csv", HOY, subir=_nada)


def _cargar_etiquetas(pg, *filas):
    return walcu_etiqueta.cargar_con(pg, _etiquetas(*filas), "e.csv", HOY, subir=_nada)


def _web() -> str:
    return cc.cargar().web


def _walcu(pg, filas, dia=HOY, run="w1"):
    """[(semana, origen, tipo, leads, citas, ventas)] cargadas el día `dia`."""
    with pg.cursor() as cur:
        cur.executemany(
            """INSERT INTO walcu_campana_semana (fecha_carga, run_id, fichero_origen, huella_fichero, semana, origen, campana,
                   tipo, leads, leads_cercana, leads_fuera, leads_sin_zona, citas, ventas, num_inexistente)
               VALUES (%s, %s, 'w.csv', 'h', %s, %s, '(sin campaña)', %s, %s, 0, 0, %s, %s, %s, 0)""",
            [(datetime(dia.year, dia.month, dia.day, 12, tzinfo=timezone.utc), run, s, o, t, n, n, c, v)
             for s, o, t, n, c, v in filas])


# ================================================================== facturas

def test_facturas_se_validan_enteras():
    assert gads_facturas.validar(_facturas("2026-10-01,VO,1500.50,Marca VO"), HOY)[0]["campana"] == "Marca VO"
    for fila, error in (("2026-10-01,KM0,1500,x", "tipo: debe ser VN o VO"), ("2026-10-01,VN,-1,x", "importe"),
                        ("2026-10-01,VN,1.500,00,x", "valores"), ("2026-10-01,VN,nan,x", "importe"),
                        ("2026-02-30,VN,1,x", "fecha válida"), ("01/10/2026,VN,1,x", "fecha válida"),
                        ("2026-12-02,VN,1,x", "posterior a hoy"), ("2026-10-01,VN,1,", "campana: vacía"),
                        ("2026-10-01,VN,1,ana@correo.es", "correo")):
        with pytest.raises(ErrorWalcu, match=re.escape(error)) as exc:
            gads_facturas.validar(_facturas("2026-09-01,VN,1,ok", fila), HOY)
        assert "ana@" not in str(exc.value)
    with pytest.raises(ErrorWalcu, match="repite"):
        gads_facturas.validar(_facturas("2026-10-01,VN,1,x", "2026-10-01,VN,1.00,x"), HOY)
    for cab in ("fecha_factura,tipo,importe,campana,cliente", "fecha_factura,tipo,importe", "tipo,fecha_factura,importe,campana"):
        with pytest.raises(ErrorWalcu, match="columnas admitidas"):
            gads_facturas.validar(_facturas("2026-10-01,VN,1,x,y", cab=cab), HOY)


def test_facturas_sustituyen_los_meses_que_traen_sin_borrar(pg):
    subidas = []
    gads_facturas.cargar_con(pg, _facturas("2026-09-11,VN,4000,A", "2026-10-01,VO,1500,B", "2026-10-26,VN,4000,A"),
                             "/Users/x/f.csv", HOY, subir=lambda c, d: subidas.append(d))
    assert subidas == ["gads/facturas/2026-12-01"]
    sep, octu = date(2026, 9, 1), date(2026, 10, 1)
    r = _cargar_facturas(pg, "2026-10-26,VN,3000,A")                    # octubre entero: se queda sin la de VO, y avisa
    assert gads.inversion(pg) == {(sep, "VN"): (400000, "facturas"), (octu, "VN"): (300000, "facturas")}
    assert r["avisos"] == ["10-2026: había facturas de VO y el fichero no las trae; el mes queda sin ellas"]
    assert _cargar_facturas(pg, "2026-10-26,VN,3000,A")["ya_cargado"]
    # Corregir y volver al fichero anterior: la primera versión ya no es la vigente, se carga otra vez
    _cargar_facturas(pg, "2026-10-26,VN,3500,A")
    assert not _cargar_facturas(pg, "2026-10-26,VN,3000,A")["ya_cargado"]
    assert gads.inversion(pg)[(octu, "VN")][0] == 300000
    assert pg.execute("SELECT count(*) FROM gads_factura").fetchone()[0] == 6
    with pytest.raises(Exception, match="solo"):
        pg.execute("DELETE FROM gads_factura")


def test_si_el_bucket_falla_no_se_escribe_nada(pg):
    from ingesta.conectores import ErrorDescarga

    def falla(c, d):
        raise ErrorDescarga("bucket")
    with pytest.raises(ErrorDescarga):
        gads_facturas.cargar_con(pg, _facturas("2026-10-26,VN,3000,A"), "f.csv", HOY, subir=falla)
    assert pg.execute("SELECT count(*) FROM gads_factura").fetchone()[0] == 0


# ================================================================== etiquetas

def test_etiquetas_se_validan_y_sustituyen_por_semanas(pg):
    for fila, error in (("2026-10-06,VN,meta,1,0,0,0", "no es lunes"), ("2026-10-05,VN,tiktok,1,0,0,0", "etiqueta"),
                        ("2026-10-05,VN,meta,-1,0,0,0", "entero no negativo"), ("2026-10-05,X,meta,1,0,0,0", "tipo")):
        with pytest.raises(ErrorWalcu, match=error):
            walcu_etiqueta.validar(_etiquetas(fila))
    with pytest.raises(ErrorWalcu, match="repite"):
        walcu_etiqueta.validar(_etiquetas("2026-10-05,VN,meta,1,0,0,0", "2026-10-05,VN,meta,2,0,0,0"))
    _cargar_etiquetas(pg, "2026-10-05,VN,meta,3,1,0,0", "2026-10-05,VO,meta,1,0,0,0", "2026-10-12,VN,otros,2,0,0,0")
    _cargar_etiquetas(pg, "2026-10-05,VN,google_ads,9,2,1,0")           # la semana entera: sin meta ni VO
    e = gads.etiquetas_semana(pg)
    assert {k: set(v) for k, v in e.items()} == {(date(2026, 10, 5), "VN"): {"google_ads"}, (date(2026, 10, 12), "VN"): {"otros"}}
    with pytest.raises(Exception, match="solo"):
        pg.execute("UPDATE walcu_web_etiqueta_semana SET leads = 0")


@pytest.mark.parametrize("fuente, medio, campana, etiqueta", [
    ("Google", "", "", "google_ads"), ("AdWords", "x", "", "google_ads"), ("bing", "CPC", "", "google_ads"),
    ("x", "ppc", "", "google_ads"), ("FB", "", "", "meta"), ("instagram", "social", "", "meta"),
    ("x", "Meta-ads", "", "meta"), ("", "", "", "sin_etiqueta"), ("newsletter", "email", "", "otros"),
    ("", "", "solo campaña", "otros"), ("facebook", "cpc", "", "meta"), ("IG", "ppc", "", "meta"),
    ("google", "meta", "", "google_ads"), ("", "cpc", "", "google_ads"), ("x", "cpc-meta", "", "meta")])
def test_etiqueta_utm_de_un_lead(wa, fuente, medio, campana, etiqueta):  # noqa: F811
    a = wa.Agregador(wa.cargar_config(), cc.cargar())
    assert a.etiqueta({"utm_source": fuente, "utm_medium": medio, "utm_campaign": campana}) == etiqueta


def test_el_script_genera_el_csv_de_etiquetas_sin_datos_personales(tmp_path, wa, capsys):  # noqa: F811
    conc = cc.cargar()
    filas = [[*f, "google", "cpc", "Marca Secreta"] for f in _leads(conc)]
    for f in filas[:2]:
        f[3] = conc.web                                                # dos leads de la web; el resto no cuenta aquí
    filas[1][-3:] = ["", "", ""]
    entrada, salida = tmp_path / "leads.csv", tmp_path / "walcu.csv"
    with entrada.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=";").writerows([[*EXPORTACION, "UTM Source", "UTM Medium", "UTM Campaign"], *filas])
    assert wa.main([str(entrada), str(salida)]) == 0
    texto = (tmp_path / "walcu_web_etiqueta.csv").read_text(encoding="utf-8")
    assert texto.splitlines() == [",".join(walcu_etiqueta.COLUMNAS), "2026-11-02,VN,google_ads,1,1,1,0",
                                  "2026-11-02,VN,sin_etiqueta,1,0,0,1"]
    assert "Secreta" not in texto + salida.read_text(encoding="utf-8") + capsys.readouterr().out
    # Sin las columnas UTM no se puede saber: no se escribe (todo saldría «sin etiqueta»)
    (tmp_path / "walcu_web_etiqueta.csv").unlink()
    with entrada.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=";").writerows([EXPORTACION, *(x[:-3] for x in filas)])
    assert wa.main([str(entrada), str(salida)]) == 0
    assert not (tmp_path / "walcu_web_etiqueta.csv").exists() and "Sin CSV de etiquetas" in capsys.readouterr().out


def _lead_web(campana, **utm):
    return {"origen": cc.cargar().web, "campana": campana, "tipo": "Nuevo", "fecha": "10/11/2026", "negociacion": "",
            "resultado_actividad": "", "estado": "", "motivo_fracaso": "", "codigo_postal": "", "sede": "", "equipo": "",
            "utm_source": "", "utm_medium": "", "utm_campaign": "", **utm}


def test_identificador_de_campana_de_meta_se_sustituye_y_suma(wa):  # noqa: F811
    a = wa.Agregador(wa.cargar_config(), cc.cargar())
    for c in ("120212345678901234", "120298765432109876", " 123456789 ", "120212345678901234.0", "1.20212E+17"):
        a.anadir(_lead_web(c))
    for c in ("12345678", "Llamar al 612345678", "612 345 678", "VN 120212345678901234"):      # no son solo el número
        a.anadir(_lead_web(c))
    filas = {f["campana"]: f["leads"] for f in walcu.validar(a.csv()).filas}
    assert filas == {"(id de campaña de Meta)": 5, "12345678": 1, "(campaña omitida)": 3}
    assert "identificadores de campaña de Meta en la campaña: 5" in a.registro() and "1202" not in a.csv().decode()
    # El control de la carga no cambia: el número en crudo se sigue rechazando
    with pytest.raises(ErrorWalcu, match="9 dígitos"):
        walcu.validar(a.csv().replace("(id de campaña de Meta)".encode(), b"120212345678901234"))


def test_el_registro_dice_cuantos_leads_cambian_a_meta(wa):  # noqa: F811
    a = wa.Agregador(wa.cargar_config(), cc.cargar())
    for fuente, medio in (("facebook", "cpc"), ("ig", "ppc"), ("facebook", "paid"), ("google", "cpc"), ("fb", "")):
        a.anadir(_lead_web("", utm_source=fuente, utm_medium=medio))
    assert "con fuente de Meta y medio de Google Ads (cuentan como meta): VN 2, VO 0." in a.registro()
    assert b"meta,4," in a.csv_etiquetas() and b"google_ads,1," in a.csv_etiquetas()


# ================================================================== atribución

S = date(2026, 6, 1)


def _atribucion(pg):
    _walcu(pg, [(S, _web(), "VN", 20, 6, 2), (S, "Google Ads", "VN", 3, 1, 0), (S, "Facebook", "VN", 50, 5, 1),
                (S, "Carwow", "VN", 7, 1, 0), (S, _web(), "VO", 4, 1, 0)])
    # El reparto viene de otra agregación (19 leads, no 20): solo se usan sus proporciones
    _cargar_etiquetas(pg, f"{S},VN,google_ads,12,3,1,0", f"{S},VN,meta,2,2,0,0", f"{S},VN,sin_etiqueta,5,1,1,0")


def test_regla_por_defecto_toda_la_web_y_google_ads(pg):
    _atribucion(pg)
    conc = cc.cargar()
    assert conc.gads_meta_a_meta is False and gads.traspaso_meta(pg, conc) == {}
    l = gads.leads_semana(pg, conc)
    assert [l[(S, "VN")][c] for c in gads.CAMPOS[:3]] == [23, 7, 2] and l[(S, "VO")]["leads"] == 4
    assert gads.sin_etiqueta_semana(pg, conc) == {(S, "VN"): pytest.approx(20 * 5 / 19)}     # VO: leads sin reparto


def test_con_la_opcion_la_web_con_etiqueta_de_meta_pasa_a_meta(pg):
    _atribucion(pg)
    pg.execute("""INSERT INTO campanas_meta_dia (descargado_at, run_id, origen, cuenta_id, dia, nivel, campana_id,
                  campana_nombre, gasto_cents, impresiones, clics, moneda, huella)
                  VALUES (now(), 'm', 'x', '1', %s, 'campana', 'c1', 'VW [VN] Golf', 10000, 1, 1, 'EUR', 'h')""", (S,))
    conc, si = cc.cargar(), replace(cc.cargar(), gads_meta_a_meta=True)

    def meta(c):
        ref.actualizar(pg, conc=c)
        r = ref.leer_referencias(pg)[(2026, "VN")]
        return r["leads"], r["citas"], r["ventas"]
    assert meta(conc) == (50, 5, 1)
    l = gads.leads_semana(pg, si)[(S, "VN")]
    assert (l["leads"], l["citas"], l["ventas"]) == (21, 5, 2)          # 20·2/19 → 2 leads; 6·2/6 → 2 citas
    antes = pg.execute("SELECT sum(leads) FROM panel_campana_semana").fetchone()
    assert meta(si) == (52, 7, 1)                                       # lo que sale de uno entra en el otro
    assert pg.execute("SELECT sum(leads) FROM panel_campana_semana").fetchone() == antes     # ni campañas ni previsión


def test_configuracion_de_la_atribucion(tmp_path):
    assert {"volkswagen.avisa.es", "google ads"} <= set(cc.cargar().gads_origenes)      # y las demás webs del grupo
    f = tmp_path / "c.yaml"
    f.write_text(FICTICIO, encoding="utf-8")
    assert cc.cargar(f).gads_origenes == ()                             # otro concesionario: nada por defecto
    f.write_text(FICTICIO + "\ngoogle_ads:\n  origenes: [web.example]\n  web_etiquetada_meta_a_meta: quizás\n", encoding="utf-8")
    with pytest.raises(cc.ErrorConfiguracion, match="google_ads"):
        cc.cargar(f)


# ================================================================== meses y referencias

def test_la_semana_va_al_mes_de_su_jueves():
    assert gads.mes_de(date(2024, 12, 30)) == date(2025, 1, 1) and gads.mes_de(date(2026, 9, 28)) == date(2026, 10, 1)
    assert gads.semanas_de(date(2025, 1, 1))[0] == date(2024, 12, 30)
    dias = [date(2025, 1, 1)]
    while len(dias) < 24:
        dias.append(gads.siguiente(dias[-1]))
    todas = [s for m in dias for s in gads.semanas_de(m)]
    assert len(todas) == len(set(todas)) and todas == sorted(todas)      # cada semana, en un mes y solo uno
    assert gads.trimestre_de(date(2026, 9, 28)) == date(2026, 10, 1)


def _anio_y_medio(pg, hasta=date(2026, 11, 23)):
    s, filas = date(2024, 12, 30), []
    while s <= hasta:
        filas += [(s, _web(), "VN", 10, 2, 1), (s, "Google Ads", "VO", 2, 1, 0)]
        s += LUNES
    _walcu(pg, filas)


def test_referencia_hasta_el_ultimo_mes_maduro_y_provisional(pg):
    _anio_y_medio(pg)
    _cargar_facturas(pg, "2025-03-03,VN,3000,A", "2026-05-11,VO,900,B", "2026-09-11,VN,4000,A", "2026-11-25,VN,4000,A")
    m = {(f["mes"], f["tipo"]): f for f in gads.leer_meses(pg, "real")}
    assert min(m)[0] == date(2025, 1, 1) and max(m)[0] == date(2026, 11, 1)
    # octubre: su última semana acaba el 01-11 y a 01-12 no tiene 8 semanas
    assert m[(date(2026, 9, 1), "VN")]["madura"] and not m[(date(2026, 10, 1), "VN")]["madura"]
    assert m[(date(2026, 10, 1), "VN")]["citas_completas"] and not m[(date(2026, 11, 1), "VN")]["citas_completas"]
    assert not m[(date(2026, 10, 1), "VN")]["ventas_completas"]
    r = gads.referencias(list(m.values()), "VN")
    assert [x["periodo"] for x in r] == ["2025", "2026 (ene-sep)"]
    assert r[1]["inversion"] == 4000 and r[1]["leads"] == 10 * 39       # sin la factura de noviembre
    assert gads.ventana(list(m.values()), 3) == [date(2026, k, 1) for k in (9, 10, 11)]
    # configurable
    gads.actualizar(pg, cfg=replace(gads.cargar_config(), semanas_maduracion=4))
    assert gads.referencias(gads.leer_meses(pg, "real"), "VN")[1]["periodo"] == "2026 (ene-oct)"
    assert "VO 2026 (ene-oct)" in gads.informe(pg)


def test_un_mes_posterior_a_la_ultima_factura_o_con_semanas_sin_cargar_no_esta_completo(pg):
    _anio_y_medio(pg)
    _cargar_facturas(pg, "2026-09-11,VN,4000,A")
    assert max(f["mes"] for f in gads.leer_meses(pg, "real")) == date(2026, 9, 1)      # octubre no es «0 €»: no se sabe
    gads.actualizar(pg)
    _walcu(pg, [(date(2026, 11, 30), _web(), "VN", 1, 0, 0)], run="w2")                # semana en curso
    _cargar_facturas(pg, "2026-12-01,VN,1000,A")
    assert max(f["mes"] for f in gads.leer_meses(pg, "real")) == date(2026, 11, 1)


def _reales(pg):
    filas = walcu.validar((REALES / "walcu_semanal_historico.csv").read_bytes()).filas
    with pg.cursor() as cur:
        cur.executemany(
            "INSERT INTO walcu_campana_semana (fecha_carga, run_id, fichero_origen, huella_fichero, "
            f"{', '.join(walcu.COLUMNAS)}) VALUES (%s, 'h', 'w.csv', 'h', {', '.join(['%s'] * len(walcu.COLUMNAS))})",
            [(datetime(2026, 11, 30, 8, tzinfo=timezone.utc), *(f[c] for c in walcu.COLUMNAS)) for f in filas])
    gads_facturas.cargar_con(pg, (REALES / "gads_facturas_2025_2026.csv").read_bytes(), "f.csv", HOY, subir=_nada)
    walcu_etiqueta.cargar_con(pg, (REALES / "walcu_web_etiqueta_historico.csv").read_bytes(), "e.csv", HOY, subir=_nada)


@con_reales
def test_referencias_y_reparto_con_los_ficheros_reales(pg):
    _reales(pg)
    filas = gads.leer_meses(pg, "real")
    obtenido = {(t, r["periodo"]): tuple(round(r[k]) for k in ("inversion", "leads", "citas", "ventas", "coste_lead",
                                                              "coste_cita", "coste_venta"))
                for t in gads.TIPOS for r in gads.referencias(filas, t)}
    assert obtenido == {("VN", "2025"): (16300, 554, 113, 34, 29, 144, 479),
                        ("VN", "2026 (ene-sep)"): (33500, 1058, 75, 27, 32, 447, 1241),
                        ("VO", "2025"): (9950, 136, 40, 15, 73, 249, 663),
                        ("VO", "2026 (ene-sep)"): (7500, 110, 36, 10, 68, 208, 750)}
    total = {}
    for (m, t), (c, _) in gads.inversion(pg).items():
        total[(m.year, t)] = total.get((m.year, t), 0) + c / 100
    assert total == {(2025, "VN"): 16300, (2026, "VN"): 41500, (2025, "VO"): 9950, (2026, "VO"): 10500}
    et = gads.leer_etiquetas(pg, "real")
    reparto = {(t, e): tuple(sum(f[c] for f in et if (f["tipo"], f["etiqueta"]) == (t, e)) for c in gads.CAMPOS[:3])
               for t in gads.TIPOS for e in ("google_ads", "sin_etiqueta", "meta")}
    assert reparto == {("VN", "google_ads"): (1097, 38, 18), ("VN", "sin_etiqueta"): (550, 124, 38),
                       ("VN", "meta"): (117, 16, 1), ("VO", "google_ads"): (107, 29, 6),
                       ("VO", "sin_etiqueta"): (155, 41, 20), ("VO", "meta"): (16, 4, 0)}
    assert pg.execute("SELECT count(*) FROM gads_factura").fetchone()[0] == 32
    assert pg.execute("SELECT count(*) FROM walcu_web_etiqueta_semana").fetchone()[0] == 367


# ================================================================== panel

def _app(panel_url):
    return crear_app(dsn=panel_url, hoy=lambda: HOY, modo_ejemplo=False)


def test_panel_con_google_ads_real_y_sin_ejemplo(pg, panel_url, personas):  # noqa: F811
    _anio_y_medio(pg)
    _cargar_facturas(pg, "2025-03-03,VN,3000,A", "2026-09-11,VN,4000,A", "2026-11-09,VO,1500,B", "2026-11-25,VN,4000,A")
    _cargar_etiquetas(pg, f"{S},VN,google_ads,12,3,1,0", f"{S},VN,sin_etiqueta,8,4,1,0", "2026-11-23,VN,meta,2,0,0,0")
    ejemplo.cargar(pg, HOY, cc.cargar())
    for rol in ("marketing", "tecnico"):
        html = dentro(_app(panel_url), rol).get(VISTAS["marketing"] + "?tipo=VN").text
        origen, b = bloques(html)["google_ads"]
        assert origen == "real" and ETIQUETA not in b, rol
        assert "Google Ads: sep–nov 2026" in b and "Últimos 3 meses completos" in b
        assert b.index("Webs del grupo: todo lo que entra por cualquier web del grupo") < b.index("Inversión según las facturas del proveedor")
        fila = re.search(r'<tr data-tipo="VN">(.*?)</tr>', b, re.S).group(1)
        # 8.000 € y 13 semanas: 130 leads, 26 citas, 13 ventas
        assert ">8.000 €<" in fila and ">130<" in fila and ">62 €<" in fila and fila.count("provisional</span>") == 4
        assert "VN 2025" in b and "VN 2026 (ene-sep)" in b
        for nombre in ("Con etiqueta de Google Ads", "Con etiqueta de Meta",
                       "Sin etiqueta (orgánico, directo y Google Ads sin etiquetar)"):
            assert nombre in b
        assert "2.º trim. 2026" in b and '>12<span class="n">25 % a cita</span>' in b and '>8<span class="n">50 % a cita' in b
        assert ("UTM Source" in b) == (rol == "tecnico")               # el método, solo para el técnico
    todo = bloques(dentro(_app(panel_url), "tecnico").get("/marketing").text)["google_ads"][1]
    assert 'data-tipo="VN"' in todo and 'data-tipo="VO"' in todo and 'data-tipo="todo"' in todo
    d = bloques(dentro(_app(panel_url), "tecnico").get("/direccion?tipo=VN").text)["google_ads"]
    assert d[0] == "real" and "8.000 €" in d[1] and "€ / venta: 615 € · provisional" in d[1]


def test_panel_sin_datos_de_google_ads_no_ensena_el_ejemplo(pg, panel_url, personas, monkeypatch):  # noqa: F811
    ejemplo.cargar(pg, HOY, cc.cargar())
    tec = dentro(_app(panel_url), "tecnico")
    for ruta in ("/marketing", "/direccion"):
        html = tec.get(ruta).text
        if "google_ads" in bloques(html):                            # la vista puede estar vacía del todo
            origen, b = bloques(html)["google_ads"]
            assert origen == "" and "Sin datos todavía" in b and "3.000 €" not in b, ruta
    assert contrato.BLOQUES["marketing"]["google_ads"] == ("panel_gads_mes", "panel_gads_etiqueta")
    # Sin reparto por etiqueta o sin facturas, la otra mitad se ve
    _anio_y_medio(pg)
    _cargar_etiquetas(pg, f"{S},VN,google_ads,12,3,1,0")
    b = bloques(tec.get("/marketing").text)["google_ads"][1]
    assert "De dónde vienen los leads de la web" in b and "facturas del proveedor" not in b


def test_otro_concesionario_sin_rastro_del_propio_en_google_ads(pg, panel_url, personas, tmp_path, monkeypatch):  # noqa: F811
    f = tmp_path / "c.yaml"
    f.write_text(FICTICIO + "\ngoogle_ads:\n  origenes: [web.example, Google Ads]\n", encoding="utf-8")
    monkeypatch.setenv("CDF_CONCESIONARIO", str(f))
    s, filas = date(2026, 1, 5), []
    while s <= date(2026, 11, 23):
        filas.append((s, "web.example", "VN", 5, 1, 0))
        s += LUNES
    _walcu(pg, filas)
    _cargar_facturas(pg, "2026-11-25,VN,700,Marca")
    for ruta in ("/marketing", "/direccion"):
        html = dentro(_app(panel_url), "tecnico").get(ruta).text
        assert "700 €" in bloques(html)["google_ads"][1]
        assert "avisa" not in html.lower() and "sevilla" not in html.lower()


# ================================================================== grupos de canal

@pytest.mark.parametrize("fuente, medio, canal, grupo", [
    ("google", "cpc", "Paid Search", "google_ads"), ("bing", "cpc", "Paid Search", "google_ads"),
    ("google", "cpc", "Cross-network", "google_ads"), ("Google", "CPC", "Unassigned", "google_ads"),
    ("tiktok", "paid", "Paid Social", "meta"), ("l.facebook.com", "cpc", "Unassigned", "meta"),
    ("facebook", "cpc", "Paid Search", "meta"), ("ig", "x", "Cross-network", "meta"), ("Meta", "ppc", "Paid Search", "meta"),
    ("META", "META T-ROC", "Organic Social", "meta"), ("meta", "META_VW_AHORRO", "Organic Social", "meta"),
    ("Meta", "", "Unassigned", "meta"), ("META", "cpc", "Cross-network", "meta"), ("metabuscador", "x", "Referral", "otros"),
    ("facebook.com", "referral", "Organic Social", "otros"),
    ("instagram", "social", "Organic Social", "otros"), ("google", "organic", "Organic Search", "organico_google"),
    ("bing", "organic", "Organic Search", "otros"), ("(direct)", "(none)", "Direct", "directo"),
    ("foro.example", "referral", "Referral", "otros")])
def test_grupos_de_canal_desde_configuracion(fuente, medio, canal, grupo):
    assert gs.cargar_config().grupos.grupo(fuente, medio, canal) == grupo


def test_configuracion_de_los_grupos(tmp_path):
    f, texto = tmp_path / "i.yaml", gs.ruta().read_text(encoding="utf-8")
    f.write_text(texto.replace("canal_ga4: [Paid Search, Cross-network]", "canal_ga4: [Paid Search]"))
    g = gs.cargar_config(f).grupos
    assert g.grupo("x", "y", "Cross-network") == "otros" and g.grupo("google", "cpc", "Cross-network") == "google_ads"
    for a, b, error in (("  directo:\n    - canal_ga4", "  otro:\n    - canal_ga4", "exactamente"),
                        ("{fuente: [google], medio: [cpc]}", "{fuente_palabra: [google]}", "no admite fuente_palabra"),
                        ("{fuente: [google], medio: [cpc]}", "{pais: [google]}", "cada condición")):
        assert a in texto
        f.write_text(texto.replace(a, b))
        with pytest.raises(cc.ErrorConfiguracion, match=error):
            gs.cargar_config(f)
    i, j, k = (texto.index(x) for x in ("  meta:\n    - canal", "  google_ads:\n    - canal", "  organico_google:\n"))
    f.write_text(texto[:i] + texto[j:k] + texto[i:j] + texto[k:])
    with pytest.raises(cc.ErrorConfiguracion, match="delante de google_ads"):
        gs.cargar_config(f)
    ors = gs.cargar_config().grupos.filtro_google_ads()["orGroup"]["expressions"]
    assert ors[0]["filter"] == {"fieldName": "sessionDefaultChannelGroup", "inListFilter": {
        "values": ["Cross-network", "Paid Search"], "caseSensitive": False}}
    assert len(ors[1]["andGroup"]["expressions"]) == 2


def test_los_canales_antiguos_no_cambian_y_los_grupos_solo_cuentan_el_dominio_de_la_marca():
    a = gs.Agregador(gs.cargar_config(), gp.cargar(), cargar_canales())
    vw, gads_c = "volkswagen.avisa.es", ["google", "cpc", "Cross-network"]
    a.sesiones(["202647", "/landing-t-roc", *gads_c], ["10", "6", "300"], vw)
    a.sesiones(["202647", "/ofertas", *gads_c], ["5", "1", "10"], "(not set)")       # sin dominio: solo en los antiguos
    a.eventos(["202647", "Lead - Nuevos", "/gracias", *gads_c], ["2"], vw)
    a.eventos(["202647", "form_start", "/gracias", *gads_c], ["9"], vw)              # no es un evento de lead
    a.campanas_sesiones(["202647", "/landing-t-roc", *gads_c, "PMax"], ["10", "6", "300"], vw)
    a.campanas_sesiones(["202647", "/landing-t-roc", *gads_c, "Ana 612345678"], ["1", "0", "0"], vw)
    a.campanas_sesiones(["202647", "/landing-t-roc", "facebook", "paid", "Paid Social", "VN"], ["7", "0", "0"], vw)
    a.campanas_eventos(["202647", "Lead - Nuevos", "/gracias", *gads_c, "PMax"], ["2"], vw)
    s = a.por_semana()[date(2026, 11, 16)]
    assert {(f["tipo"], f["canal"], f["marca"]): f["sesiones"] for f in s.filas if f["sesiones"]} == {
        ("VN", "pagado", "propia"): 10, ("sin_tipo", "pagado", "sin_marca"): 5}
    assert [(f["tipo"], f["canal"], f["sesiones"], f["lead_nuevos"]) for f in s.grupos] == [("VN", "google_ads", 10, 2)]
    assert [(f["campana"], f["sesiones"], f["lead_nuevos"]) for f in s.campanas] == [("(campaña omitida)", 1, 0),
                                                                                     ("PMax", 10, 2)]


def test_series_por_grupo_y_campana_en_la_base(pg, monkeypatch):
    import test_ga4_series as t
    gs.cargar(pg, t._cliente(t.Api(), monkeypatch), "4567", t.S1, t.HOY, t.HOY, subir=t.Bucket())
    g = {(x, c): n for x, c, n in pg.execute("SELECT tipo, canal, sesiones FROM ga4_canal_semana_vigente WHERE semana = %s "
                                            "AND sesiones > 0", (t.S3,))}
    assert g == {("VN", "organico_google"): 100, ("VN", "meta"): 50, ("VO", "directo"): 80, ("sin_tipo", "google_ads"): 30}
    assert pg.execute("SELECT tipo, campana, sesiones, sesiones_interaccion FROM ga4_gads_campana_semana_vigente "
                      "WHERE semana = %s", (t.S3,)).fetchall() == [("sin_tipo", t.CAMPANA, 30, 10)]
    assert pg.execute("SELECT bool_and(con_grupos) FROM ga4_intencion_carga_vigente").fetchone()[0]


# ================================================================== informe

P = ag.protocolo()


def _sem(n, desde=date(2025, 1, 6)):
    return [desde + k * LUNES for k in range(n)]


def test_semanas_apagadas_y_episodios():
    sem = _sem(30)
    serie = {s: 100.0 for s in sem}
    serie[sem[5]] = 0                       # sin 8 semanas anteriores: no se juzga
    serie[sem[15]] = 9
    serie[sem[16]] = 0                      # el mismo apagado sigue
    serie[sem[24]] = 10                     # el 10 % justo no está por debajo
    off = ag.apagadas(serie, P)
    assert off == [sem[15], sem[16]] and ag.episodios(off, P) == [sem[15]]
    assert ag.apagadas({s: v / 10 for s, v in serie.items()}, P) == []         # mediana por debajo del mínimo
    del serie[sem[12]]
    assert ag.apagadas(serie, P) == []                                         # una semana sin cargar no es un 0
    objetivo = {s: 50.0 if s < sem[15] else 40.0 for s in sem}
    assert ag.cambios([sem[15]], objetivo, P) == [pytest.approx(-0.2)]
    assert ag.cambios([sem[28]], objetivo, P) == []                            # sin las 4 semanas siguientes


def test_el_protocolo_se_valida(tmp_path):
    f, texto = tmp_path / "g.yaml", gads.ruta().read_text(encoding="utf-8")
    f.write_text(texto.replace("episodios_minimos: 3", "episodios_minimos: tres"))
    with pytest.raises(cc.ErrorConfiguracion, match="episodios_minimos"):
        ag.protocolo(gads.cargar_config(f))
    f.write_text(texto.replace("ventana_meses: 3", "ventana_meses: 0"))
    with pytest.raises(cc.ErrorConfiguracion, match="ventana_meses"):
        gads.cargar_config(f)


def test_la_parcial_quita_meta_y_google_ads():
    rng = np.random.default_rng(4)
    sem = _sem(150)
    g, m = np.exp(6 + rng.normal(0, 0.5, 150)), np.exp(6 + rng.normal(0, 0.5, 150))

    def serie(log):
        return {s: float(np.exp(log[k] + rng.normal(0, 0.05))) for k, s in enumerate(sem)}
    senal, leads = serie(0.8 * np.log(g)), serie(0.7 * np.log(g) + 0.2 * np.log(m))
    gads_s, meta_s = ({s: float(v[k]) for k, s in enumerate(sem)} for v in (g, m))
    solo_meta = gi.correlaciones(senal, leads, meta_s, 0, 26)[0]
    las_dos = gi.correlaciones(senal, leads, meta_s, 0, 26, (gads_s,))[0]
    assert solo_meta.r_parcial > 0.9 and abs(las_dos.r_parcial) < 0.3
    assert gi.correlaciones(gads_s, leads, meta_s, 0, 26, (gads_s,))[0].r_parcial is None   # ella misma es el control


def _ga4(pg, sem, off=(), grupos=True, arrastre=0.6):
    """VN: google_ads con apagados en `off`, y orgánico y directo que caen con él (arrastre)."""
    rng = np.random.default_rng(11)
    carga = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
    for k, s in enumerate(sem):
        pg.execute("""INSERT INTO ga4_intencion_carga (run_id, cargado_at, origen, propiedad_id, semana, huella, filas,
                      version_paginas, con_grupos) VALUES (%s, %s, 'p', '1', %s, 'h', 1, 'v', %s)""", (f"r{k}", carga, s, grupos))
        if not grupos:
            continue
        apagado = any(o <= s < o + 4 * LUNES for o in off)
        ads = 0 if apagado else int(rng.integers(180, 220))
        org = int(rng.integers(390, 410) * ((1 - arrastre) if apagado else 1))
        for canal, n, leads in (("google_ads", ads, ads // 20), ("organico_google", org, org // 100), ("directo", 50, 1),
                                ("meta", 80, 1)):
            pg.execute("""INSERT INTO ga4_canal_semana (run_id, semana, tipo, canal, sesiones, sesiones_interaccion,
                          tiempo_interaccion, lead_nuevos, click_llamada_email) VALUES (%s, %s, 'VN', %s, %s, %s, %s, %s, 1)""",
                       (f"r{k}", s, canal, n, n // 2, n * 30.0, leads))
        for campana, n in (("VN Marca", ads * 3 // 4), ("VN Pequeña", min(1, ads))):
            if n:
                pg.execute("INSERT INTO ga4_gads_campana_semana (run_id, semana, tipo, campana, sesiones, sesiones_interaccion, "
                           "tiempo_interaccion, lead_nuevos) VALUES (%s, %s, 'VN', %s, %s, %s, %s, 2)",
                           (f"r{k}", s, campana, n, n // 4, n * 10.0))


def _informe(pg, off, **k):
    sem = _sem(99)
    _ga4(pg, sem, [sem[i] for i in off], **k)
    _walcu(pg, [(s, _web(), "VN", 10 + i % 3, 2, 1) for i, s in enumerate(sem)])
    _cargar_etiquetas(pg, *(f"{s},VN,{e},{n},1,0,0" for s in sem for e, n in (("google_ads", 4), ("sin_etiqueta", 6))))
    _cargar_facturas(pg, *(f"2025-{m:02d}-03,VN,1000,VN Marca" for m in range(2, 13)), "2026-01-07,VO,500,VO")
    return sem, ag.informe(pg, HOY)


def test_informe_con_tres_apagados(pg):
    sem, texto = _informe(pg, (20, 45, 70))
    assert "Protocolo fijado de antemano" in texto and P.version in texto
    uno = texto.split("1. Cuándo hubo Google Ads · VN")[1].split("1. Cuándo")[0]
    marzo = next(x for x in uno.splitlines() if x.strip().startswith("03-2025"))
    assert "1.000 €" in marzo and "VN Marca" in marzo and "¡" not in marzo
    assert "¡SESIONES SIN FACTURA!" not in next(x for x in uno.splitlines() if x.strip().startswith("03-2026"))      # sin factura posterior, no se sabe
    vo = texto.split("1. Cuándo hubo Google Ads · VO")[1].split("2. De dónde")[0]
    assert "¡FACTURA SIN SESIONES!" in next(x for x in vo.splitlines() if x.strip().startswith("01-2026"))
    assert "¡SESIONES SIN FACTURA!" in next(x for x in uno.splitlines() if x.strip().startswith("01-2026"))
    for i in (20, 45, 70):
        assert f"{sem[i]:%d-%m-%Y}" in uno.split("Semanas apagadas")[1]
    # 2. GA4 atribuye a google_ads más de lo que dice la etiqueta: parte de los «sin etiqueta» serían suyos
    dos = texto.split("2. De dónde vienen los leads de la web · VN")[1].split("2. De dónde")[0]
    fila = next(x for x in dos.splitlines() if x.strip().startswith("2025-T1"))
    ga4, reparto, estimada = fila.split("|")
    assert "40 %" in reparto and "60 %" in reparto
    assert all(0 <= int(x.strip().rstrip(" %")) <= 100 for x in estimada.split("/"))
    # 3. apagados: el orgánico cae un 60 % con ellos
    tres = texto.split("3. ¿Google Ads arrastra el orgánico? · VN")[1].split("3. ¿")[0]
    assert "Episodios de apagado: 3" in tres
    caida = re.search(r"orgánico de Google y directo: cambio medio ([-−+\d,]+) %", tres).group(1)
    assert -60 < float(caida.replace(",", ".").replace("−", "-")) < -45
    assert "leads de Walcu sin etiqueta: cambio medio" in tres
    # 4. calidad por campaña, con las pequeñas juntas
    cuatro = texto.split("4. Calidad del clic · VN")[1].split("4. Calidad")[0]
    marca = next(x for x in cuatro.splitlines() if "VN Marca" in x)
    assert "25 %" in marca and " 10 " in marca
    assert "(resto de campañas)" in cuatro and "VN Pequeña" not in cuatro and "= organico_google" in cuatro
    # 5. el objetivo nuevo, con la parcial y el veredicto de cada señal
    cinco = texto.split("5. Señales para los leads de Walcu de Google Ads · VN")[1]
    assert "sin Meta ni Google Ads" in cinco and "5b. Validación con origen móvil · VN" in cinco
    assert re.search(r"VN · PASAN \d+ de \d+:", cinco) and "sesiones · organico_google" in cinco


def test_informe_con_menos_de_tres_apagados_no_concluye(pg):
    _, texto = _informe(pg, (20, 45))
    tres = texto.split("3. ¿Google Ads arrastra el orgánico? · VN")[1].split("3. ¿")[0]
    assert "Episodios de apagado: 2" in tres and tres.count("no hay bastantes apagados para concluir (2 con datos") == 2
    assert "cambio medio" not in tres


def test_informe_sin_series_por_grupo_pide_la_carga(pg):
    _ga4(pg, _sem(5), grupos=False)                                  # cargadas antes de la 0027: no son ceros
    texto = ag.informe(pg, HOY)
    assert "make ga4-series" in texto and "1. Cuándo" not in texto


# ================================================================== exportación

def test_exportador_con_columnas_cerradas_y_sin_nada_mas(pg):
    sem = _sem(4)
    _ga4(pg, sem)
    filas = list(csv.DictReader(io.StringIO(ag.exportar(pg))))
    assert list(filas[0]) == ["semana", "serie", "canal", "campana", "valor"]
    cabecera, *resto = ag.exportar(pg).splitlines()
    assert cabecera == "semana,serie,canal,campana,valor" and all(x.count(",") == 4 for x in resto)
    permitidas = {f"{c}_{t}" for c in (*gs.COLUMNAS_GRUPO, *gi.protocolo().senales) for t in ("VN", "VO", "sin_tipo")}
    assert {f["serie"] for f in filas} <= permitidas
    assert {f["canal"] for f in filas} <= {*gg.TODOS, *gi.protocolo().grupos_canal}
    assert {f["campana"] for f in filas if f["canal"] != "google_ads"} == {""}
    assert {f["campana"] for f in filas if f["canal"] == "google_ads"} == {"", "VN Marca", "VN Pequeña"}
    assert all(f["semana"] in {s.isoformat() for s in sem} and float(f["valor"]) > 0 for f in filas)
    directo = [f for f in filas if (f["serie"], f["canal"]) == ("sesiones_VN", "directo")]
    assert [f["valor"] for f in directo] == ["50"] * 4


def test_ordenes_del_makefile():
    mk = (Path(__file__).resolve().parent.parent / "Makefile").read_text(encoding="utf-8")
    for orden in ("gads-cargar", "walcu-etiqueta-cargar", "referencias-gads", "gads-ga4-informe", "ga4-series-exportar"):
        assert re.search(rf"^{orden}: ## ", mk, re.M), orden
