"""Tipo del gasto de Meta por el nombre, negociaciones de Walcu por semana y comparación anual por fechas (hito 1b,
comparacion-anual). Las pruebas con los ficheros reales de ~/cdf_walcu se saltan donde no están."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

import pytest

from ingesta import campanas as cmp
from ingesta import comparacion_anual as ca
from ingesta import concesionario as cc
from ingesta import referencias_meta as ref
from ingesta import walcu_negociaciones as wn
from ingesta.walcu import ErrorWalcu
from panel import ejemplo
from panel.app import crear_app
from test_contrato_panel import ETIQUETA, a_real, bloques, personas  # noqa: F401
from test_google_ads import _cargar_facturas
from test_panel import dentro
from test_walcu_meta_hist import HOY, Bucket, _meta, _walcu, reloj, wa  # noqa: F401

CDF = Path.home() / "cdf_walcu"


# ================================================================== 1. tipo de las campañas de Meta

@pytest.mark.parametrize("nombre, tipo", [
    ("VW [VN][2026] T-Roc noviembre", "VN"), ("VW [VO] [2025] Boutique Ocasión", "VO"),
    ("VN [2025] VW Taigo febrero - landing", "VN"), ("VO [2025] Avisa Days marzo - leadgen", "VO"),
    ("Test - VW [VN][2026] ID Polo", "VN"),                  # la etiqueta, en cualquier sitio
    ("VW [RENTING][2026] Tiguan", "VN"), ("Renting T-Cross", "VN"),
    ("VW [VN][VO] Feria", None), ("AWARENESS - Tráfico blog", None), ("VNX promo", None), ("Rentings", None)])
def test_tipo_del_gasto_por_el_nombre(nombre, tipo):
    assert cmp.cargar().tipo_gasto(nombre) == tipo


def test_palabras_del_tipo_en_la_configuracion(tmp_path):
    texto = (Path(__file__).resolve().parent.parent / "config" / "campanas.yaml").read_text(encoding="utf-8")
    assert "RENTING: VN" in texto
    f = tmp_path / "campanas.yaml"
    f.write_text(texto.replace("RENTING: VN", "RENTING: ambos"), encoding="utf-8")
    with pytest.raises(cmp.ErrorCampanas, match="tipo_gasto"):
        cmp.cargar(f, catalogo={})
    f.write_text(texto.replace("tipo_gasto:\n  palabras:\n    RENTING: VN", ""), encoding="utf-8")
    assert cmp.cargar(f, catalogo={}).tipo_gasto("VW [RENTING][2026] Tiguan") is None


# Tabla del encargo (euros, por fechas de calendario); se admite un 1 % por redondeos de la API
ESPERADO = {"meta_campanas_2025.xlsx": {"VN": 9092.87, "VO": 6670.35, "excluida": 2231.69, "total": 15763.22},
            "meta_campanas_2026.csv": {"VN": 25986.41, "VO": 17232.28, "excluida": 0, "total": 43218.69}}


@pytest.mark.parametrize("fichero", list(ESPERADO))
def test_clasificacion_de_las_campanas_de_los_ficheros_reales(wa, fichero):  # noqa: F811
    ruta = CDF / fichero
    if not ruta.is_file():
        pytest.skip(f"sin {ruta} (solo en el Mac)")
    campanas, conc = cmp.cargar(), cc.cargar()
    sumas = dict.fromkeys(("VN", "VO", "excluida", "sin_asignar"), 0.0)
    renting = 0.0
    for f in wa.leer(ruta, {"nombre": "Nombre de la campaña", "gasto": "Importe gastado (EUR)"}):
        g = float(f["gasto"] or 0)
        if conc.otra_marca(f["nombre"]) or conc.otra_empresa(f["nombre"]):
            sumas["excluida"] += g                           # posventa y otras marcas, como ahora
            continue
        t = campanas.tipo_gasto(f["nombre"])
        sumas[t or "sin_asignar"] += g
        renting += g if "renting" in f["nombre"].lower() else 0
    e = ESPERADO[fichero]
    for k in ("VN", "VO", "excluida"):
        assert sumas[k] == pytest.approx(e[k], rel=0.01, abs=0.01), k
    assert sumas["VN"] + sumas["VO"] + sumas["sin_asignar"] == pytest.approx(e["total"], rel=0.01)
    assert sumas["sin_asignar"] == 0                         # todas las que gastan dicen su tipo
    if fichero.endswith("2026.csv"):
        assert renting == pytest.approx(1742.48, rel=0.01)   # el renting va a VN


def test_referencias_con_campana_con_tipo_sin_leads_y_sin_tipo(pg):
    """Antes, el gasto de una semana sin leads de Walcu se quedaba solo en «todo»."""
    _meta(pg, date(2025, 3, 10), "1", "VN [2025] VW Taigo febrero - landing", 500)           # con tipo, sin leads
    _meta(pg, date(2025, 3, 11), "2", "VW [RENTING][2025] Tiguan", 100)                       # renting: VN
    _meta(pg, date(2025, 3, 12), "3", "Campaña general", 80)                                  # sin tipo, con leads
    _meta(pg, date(2025, 3, 13), "4", "AWARENESS - Tráfico blog", 20)                         # sin tipo ni leads
    _walcu(pg, "2025-03-10,Facebook,Campaña general,VN,3,0,0,3,0,0,0",
           "2025-03-10,Facebook,Campaña general,VO,1,0,0,1,0,0,0")
    r = ref.leer_referencias(pg)
    assert r[(2025, "VN")]["gasto_cents"] == 50_000 + 10_000 + 6_000
    assert r[(2025, "VO")]["gasto_cents"] == 2_000
    assert r[(2025, "todo")]["gasto_cents"] == 70_000         # los 20 € sin asignar, solo en «todo»


# ================================================================== 3. exclusiones con la lista de esta instancia

@pytest.mark.parametrize("llamante, vendedor, fuera", [
    ("Pellegrini Ana", "Ana Pellegrini", True), ("ANA PELLEGRINI", "pellegrini, ana", True),
    ("Pellegrini Ana", "Otro Comercial", False), ("Un Cliente", "Ana Pellegrini", False), ("", "", False)])
def test_consultas_generales_de_esta_instancia(llamante, vendedor, fuera):
    assert cc.cargar().consulta_general(llamante, vendedor) is fuera


# ================================================================== 2. negociaciones por semana (walcu_agregar)

NEGS_CAB = ["Cliente", "Teléfono", "Estado", "Fecha Negociación", "Fecha de cierre", "Tipo negociación", "Modelo",
            "Sede", "Equipo", "Origen Negociación"]
NEGS = [
    # vendida: abierta en octubre y cerrada en noviembre, cuenta en las dos semanas
    ["Ana Pérez", "600111222", "Cerrada / Vendido", "15/10/2026", "05/11/2026", "Nuevo", "T-ROC 1.5", "Sevilla", "VN",
     "Facebook Lead Ads"],
    ["Luis Gil", "600111223", "En curso", "16/10/2026", "", "Nuevo", "Golf", "Sevilla", "VN", "facebook"],
    ["Eva Mora", "600111224", "En curso", "14/10/2026", "", "Km0", "Polo", "Sevilla", "VO", "volkswagen.avisa.es"],
    ["Pepe Ruiz", "600111225", "Cerrada / Vendido", "01/09/2026", "04/11/2026", "VO", "Golf", "Sevilla", "VO",
     "Google Ads"],
    ["Raro", "600111226", "En curso", "13/10/2026", "", "Nuevo", "Golf", "Sevilla", "VN", "Portal raro"],   # otros
    # Covey (empresa del grupo) y un coche de otra marca, fuera; la web de Cartuja Motor (Google Ads) y una sede de otra
    # marca con un coche de la marca, dentro
    ["X1", "600111227", "Cerrada / Vendido", "13/10/2026", "06/11/2026", "Nuevo", "Golf", "Sevilla", "VN",
     "cartujamotor.com"],
    ["X2", "600111228", "En curso", "13/10/2026", "", "Nuevo", "Golf", "Covey Autocasión", "VN", "Facebook"],
    ["X3", "600111229", "Cerrada / Vendido", "13/10/2026", "06/11/2026", "Nuevo", "Ibiza", "Avisa SEAT", "VN",
     "Facebook"],
    ["X4", "600111230", "En curso", "13/10/2026", "", "Nuevo", "Cupra Formentor", "Sevilla", "VN", "Facebook"],
]


def _exportacion_negs(tmp_path, cab=NEGS_CAB, filas=NEGS):
    ruta = tmp_path / "negociaciones.csv"
    with ruta.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=";").writerows([cab, *filas])
    return str(ruta)


def test_negociaciones_por_apertura_y_por_cierre_con_su_origen(tmp_path, capsys, wa):  # noqa: F811
    semana, ventas = tmp_path / "walcu_negociaciones_semana.csv", tmp_path / "walcu_ventas.csv"
    assert wa.main(["--negociaciones", _exportacion_negs(tmp_path), "--negociaciones-semana", str(semana),
                    "--ventas", str(ventas)]) == 0
    texto = semana.read_text(encoding="utf-8")
    assert texto.splitlines() == [
        "semana,fecha,origen,tipo,modelo,n",
        "2026-08-31,apertura,Google Ads,VO,Golf,1",
        "2026-10-12,apertura,Facebook,VN,Golf,1",
        "2026-10-12,apertura,Facebook,VN,Ibiza,1",
        "2026-10-12,apertura,Facebook,VN,T-Roc,1",
        "2026-10-12,apertura,cartujamotor.com,VN,Golf,1",
        "2026-10-12,apertura,otros,VN,Golf,1",
        "2026-10-12,apertura,volkswagen.avisa.es,VO,Polo,1",
        "2026-11-02,cierre_vendida,Facebook,VN,Ibiza,1",
        "2026-11-02,cierre_vendida,Facebook,VN,T-Roc,1",
        "2026-11-02,cierre_vendida,Google Ads,VO,Golf,1",
        "2026-11-02,cierre_vendida,cartujamotor.com,VN,Golf,1"]
    # Las ventas por fecha de cierre, sin duplicar: las mismas cuatro
    assert ventas.read_text().splitlines()[1:] == ["2026-11-02,VN,Golf,1", "2026-11-02,VN,Ibiza,1",
                                                   "2026-11-02,VN,T-Roc,1", "2026-11-02,VO,Golf,1"]
    registro = capsys.readouterr().out
    for t in ("Negociaciones leídas: 9, 4 vendidas.", "por sede, equipo u origen: 1 (0 vendidas)",
              "coche de otra marca, VN: 1 (0 vendidas)", "abiertas que cuentan: 7",
              "make walcu-negociaciones-cargar FICHERO="):
        assert t in registro, t
    for personal in ("Ana", "600111222", "Pérez", "X1"):
        assert personal not in texto and personal not in registro
    wn.validar(semana.read_bytes())                          # lo acepta el servidor


def test_negociaciones_por_semana_sin_fecha_u_origen_no_escribe_nada(tmp_path, capsys, wa):  # noqa: F811
    for quitar in ("Fecha Negociación", "Origen Negociación"):
        cab = [c for c in NEGS_CAB if c != quitar]
        filas = [[v for c, v in zip(NEGS_CAB, f) if c != quitar] for f in NEGS]
        (tmp_path / quitar[:5]).mkdir()
        salida = tmp_path / quitar[:5] / "s.csv"
        assert wa.main(["--negociaciones", _exportacion_negs(tmp_path / quitar[:5], cab, filas),
                        "--negociaciones-semana", str(salida)]) == 1
        assert quitar in capsys.readouterr().err and not salida.exists()
    # Sin pedir el CSV por semana, esas columnas pueden faltar (ventas como hasta ahora)
    cab = [c for c in NEGS_CAB if c not in ("Fecha Negociación", "Origen Negociación")]
    filas = [[v for c, v in zip(NEGS_CAB, f) if c in cab] for f in NEGS]
    assert wa.main(["--negociaciones", _exportacion_negs(tmp_path, cab, filas), "--ventas",
                    str(tmp_path / "v.csv")]) == 0


def test_csv_de_negociaciones_se_valida_y_sustituye_por_semanas(pg):
    malo = b"semana,fecha,origen,tipo,modelo,n\n2026-11-03,apertura,Facebook,VN,Golf,1\n"     # martes
    with pytest.raises(ErrorWalcu, match="semana"):
        wn.validar(malo)
    with pytest.raises(ErrorWalcu, match="fecha"):
        wn.validar(b"semana,fecha,origen,tipo,modelo,n\n2026-11-02,cierre,Facebook,VN,Golf,1\n")
    with pytest.raises(ErrorWalcu, match="parece"):
        wn.validar(b"semana,fecha,origen,tipo,modelo,n\n2026-11-02,apertura,600123456,VN,Golf,1\n")
    uno = b"semana,fecha,origen,tipo,modelo,n\n2026-11-02,apertura,Facebook,VN,Golf,3\n2026-11-09,apertura,Facebook,VN,Golf,1\n"
    dos = b"semana,fecha,origen,tipo,modelo,n\n2026-11-09,apertura,Facebook,VN,Golf,5\n"
    wn.cargar_con(pg, uno, "a.csv", HOY, subir=Bucket())
    assert wn.cargar_con(pg, uno, "a.csv", HOY, subir=Bucket())["ya_cargado"]
    wn.cargar_con(pg, dos, "b.csv", HOY, subir=Bucket())
    assert dict(pg.execute("SELECT semana, sum(n) FROM walcu_negociaciones_semana_vigente GROUP BY 1").fetchall()) == {
        date(2026, 11, 2): 3, date(2026, 11, 9): 5}
    assert pg.execute("SELECT count(*) FROM walcu_negociaciones_semana").fetchone()[0] == 3     # nada se borra


# ================================================================== 2. comparación anual

def _escenario(pg):
    _meta(pg, date(2025, 3, 10), "1", "VN [2025] VW Taigo febrero - landing", 500)    # VN sin leads en Walcu
    _meta(pg, date(2026, 3, 2), "2", "VW [RENTING][2026] Tiguan", 100)                # renting: VN
    _meta(pg, date(2026, 3, 3), "3", "Campaña general", 60)                           # sin tipo: por sus leads
    _meta(pg, date(2026, 3, 4), "4", "AWARENESS - Tráfico blog", 20)                  # sin tipo ni leads
    _meta(pg, date(2026, 3, 5), "5", "VW [PV] [2026] Pintura rápida", 30)              # posventa: fuera
    _cargar_facturas(pg, "2026-02-10,VN,300,A", "2025-05-01,VO,100,B")
    _walcu(pg, "2025-03-10,Facebook,VN [2025] VW Taigo febrero,VN,5,0,0,5,0,0,0",
           "2026-03-02,Facebook,Campaña general,VN,3,0,0,3,0,0,0",
           "2026-03-02,Facebook,Campaña general,VO,1,0,0,1,0,0,0",
           "2026-03-02,volkswagen.avisa.es,(sin campaña),VN,7,0,0,7,0,0,0",
           "2026-03-02,Google Ads,(sin campaña),VO,2,0,0,2,0,0,0",
           "2026-03-02,Carwow,(sin campaña),VN,9,0,0,9,0,0,0",
           "2026-11-09,Facebook,Campaña general,VN,1,0,0,1,0,0,0")
    wn.cargar_con(pg, b"semana,fecha,origen,tipo,modelo,n\n"
                      b"2026-03-02,apertura,Facebook,VN,Golf,4\n2026-03-02,cierre_vendida,Facebook,VN,Golf,2\n"
                      b"2026-03-02,apertura,volkswagen.avisa.es,VO,Polo,3\n"
                      b"2026-03-02,cierre_vendida,Google Ads,VO,Polo,1\n2026-03-02,apertura,Carwow,VN,Golf,9\n"
                      b"2025-06-02,apertura,Facebook,VN,Golf,1\n", "negs.csv", HOY, subir=Bucket())


def _filas(pg):
    return {(f["anio"], f["periodo"], f["canal"], f["tipo"]): f for f in ca.leer(pg, "real")[1]}


def test_comparacion_anual_por_fechas(pg):
    _escenario(pg)
    dia, _ = ca.leer(pg, "real")
    assert dia == date(2026, 3, 5)                    # el último día de Meta (Walcu llega más lejos)
    f = _filas(pg)
    cols = ("gasto_cents", "leads", "negociaciones", "ventas")
    # Año en curso, del 1 de enero al corte
    # «Campaña general» se reparte por sus leads de todas sus semanas: 4 de VN (también el de noviembre) y 1 de VO
    assert tuple(f[(2026, "hasta_dia", "meta", "VN")][c] for c in cols) == (10_000 + 4_800, 3, 4, 2)
    assert tuple(f[(2026, "hasta_dia", "meta", "VO")][c] for c in cols) == (1_200, 1, 0, 0)
    assert f[(2026, "hasta_dia", "meta", "sin_asignar")]["gasto_cents"] == 2_000         # a la vista, no desaparece
    assert f[(2026, "hasta_dia", "meta", "sin_asignar")]["leads"] is None
    assert tuple(f[(2026, "hasta_dia", "google_ads", "VN")][c] for c in cols) == (30_000, 7, 0, 0)
    assert tuple(f[(2026, "hasta_dia", "google_ads", "VO")][c] for c in cols) == (0, 2, 3, 1)
    assert f[(2026, "hasta_dia", "google_ads", "VO")]["fuente_gasto"] == "facturas"
    assert (f[(2026, "hasta_dia", "meta", "VN")]["semanas"], f[(2026, "hasta_dia", "meta", "VN")]["semanas_walcu"]) == (10, 1)
    # Año anterior entero: el Taigo de VN sin leads cuenta en VN; la factura de mayo, en Google Ads VO
    assert tuple(f[(2025, "completo", "meta", "VN")][c] for c in cols) == (50_000, 5, 1, 0)
    assert f[(2025, "completo", "google_ads", "VO")]["gasto_cents"] == 10_000
    # Año anterior hasta el mismo día: sin Meta, sin Walcu, sin negociaciones ni facturas en esas fechas (NULL, no 0)
    assert all(f[(2025, "hasta_dia", "meta", "VN")][c] is None for c in cols)
    assert f[(2025, "hasta_dia", "google_ads", "VO")]["gasto_cents"] is None
    assert (2025, "hasta_dia", "google_ads", "sin_asignar") not in f


def test_sin_negociaciones_cargadas_no_son_ceros(pg):
    _meta(pg, date(2026, 3, 2), "2", "VW [VN][2026] Golf marzo", 100)
    _meta(pg, date(2026, 3, 9), "2", "VW [VN][2026] Golf marzo", 0)          # Meta hasta después de la semana
    _walcu(pg, "2026-03-02,Facebook,VW [VN][2026] Golf marzo,VN,3,0,0,3,0,0,0")
    f = _filas(pg)[(2026, "hasta_dia", "meta", "VN")]
    assert (f["gasto_cents"], f["leads"], f["negociaciones"], f["ventas"]) == (10_000, 3, None, None)


def test_periodos_y_el_29_de_febrero():
    assert ca.periodos(date(2028, 2, 29)) == [(2027, "completo", date(2027, 1, 1), date(2027, 12, 31)),
                                              (2027, "hasta_dia", date(2027, 1, 1), date(2027, 2, 28)),
                                              (2028, "hasta_dia", date(2028, 1, 1), date(2028, 2, 29))]


# ================================================================== panel

def _app(panel_url):
    return crear_app(dsn=panel_url, hoy=lambda: HOY, modo_ejemplo=False)


def test_panel_con_vn_y_vo_separados(pg, panel_url, personas):  # noqa: F811
    _escenario(pg)
    tec = dentro(_app(panel_url), "tecnico")
    origen, b = bloques(tec.get("/marketing?tipo=VN").text)["anual_meta"]
    assert origen == "real" and ETIQUETA not in b
    assert "Comparación anual (por fechas): hasta el 5 mar" in b
    assert "Por fechas: negociaciones abiertas y ventas cerradas en el periodo, como en Walcu" in b
    gads = bloques(tec.get("/marketing?tipo=VN").text)["anual_google_ads"][1]       # en su subpestaña
    assert 'data-canal="meta" data-tipo="VN"' in b and 'data-canal="google_ads" data-tipo="VN"' in gads
    assert 'data-tipo="VO"' not in b and 'data-canal="google_ads"' not in b       # solo VN y solo Meta
    assert "2025" in b and "2025 hasta el 5 mar" in b and "2026 hasta el 5 mar" in b
    meta_vn = re.search(r'data-canal="meta" data-tipo="VN">(.*?)</table>', b, re.S).group(1)
    venta = re.search(r'data-medida="por_venta">(.*?)</tr>', meta_vn, re.S).group(1)
    assert ">74 €<" in venta                                               # 148 € entre 2 ventas cerradas
    assert "sin asignar a VN ni a VO" in b and "2026 hasta el 5 mar: 20 €" in b
    assert "según factura" in gads
    todo = bloques(tec.get("/marketing").text)
    assert todo["anual_meta"][1].count("<table") == 2 and todo["anual_google_ads"][1].count("<table") == 2
    assert 'data-canal="google_ads" data-tipo="VO"' in todo["anual_google_ads"][1]
    # Las referencias por cohorte siguen, con su nombre nuevo
    assert "Por mes del lead: qué dieron los leads de cada periodo" in tec.get("/marketing").text
    # Dirección: coste por venta del año en curso por canal y tipo
    d = bloques(tec.get("/direccion?tipo=VO").text)["anual"]
    assert d[0] == "real" and "Coste por venta por fechas: 2026 hasta el 5 mar" in d[1]
    assert 'data-canal="google_ads" data-tipo="VO"' in d[1] and 'data-tipo="VN"' not in d[1]
    dvo = re.search(r'data-canal="google_ads" data-tipo="VO">(.*?)</div>', d[1], re.S).group(1)
    assert ">0 €<" in dvo and "1 ventas cerradas" in dvo
    todo_d = bloques(tec.get("/direccion").text)["anual"][1]
    assert todo_d.count('class="kpi-valor"') == 4


def test_bloque_anual_sin_datos_no_ensena_el_ejemplo(pg, panel_url, personas):  # noqa: F811
    ejemplo.cargar(pg, HOY, cc.cargar())
    assert pg.execute("SELECT count(*) FROM panel_comparacion_anual WHERE origen = 'ejemplo'").fetchone()[0]
    a_real(pg, "panel_gads_mes")                    # otra tabla real: las vistas se abren y el bloque anual, vacío
    for ruta, nombre in (("/marketing", "anual_meta"), ("/marketing", "anual_google_ads"), ("/direccion", "anual")):
        origen, b = bloques(dentro(_app(panel_url), "tecnico").get(ruta).text)[nombre]
        assert origen == "" and "Sin datos todavía" in b and ETIQUETA not in b, ruta
    # En el modo ejemplo explícito, sí, con su etiqueta
    app = crear_app(dsn=panel_url, hoy=lambda: HOY, modo_ejemplo=True)
    origen, b = bloques(dentro(app, "tecnico").get("/marketing").text)["anual_meta"]
    assert origen == "ejemplo" and ETIQUETA in b


def test_el_csv_de_negociaciones_tiene_columnas_cerradas():
    assert wn.COLUMNAS == ("semana", "fecha", "origen", "tipo", "modelo", "n")
    with pytest.raises(ErrorWalcu, match="columnas"):
        wn.validar(io.BytesIO(b"semana,fecha,origen,tipo,modelo,n,cliente\n").getvalue())
