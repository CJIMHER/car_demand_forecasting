"""Atribución por canal de los leads y negociaciones de Walcu (hito 1b, canales-pestanas, parte A): Meta, Google Ads
(todas las webs del grupo) y otros; Recuperación por el canal del lead original del mismo cliente."""

from __future__ import annotations

import csv
import re

import pytest

from ingesta import concesionario as cc
from ingesta import referencias_meta as ref
from test_walcu_meta_hist import wa  # noqa: F401


@pytest.mark.parametrize("origen, canal", [
    ("Facebook", "meta"), ("facebook", "meta"),
    ("volkswagen.avisa.es", "google_ads"), ("Google Ads", "google_ads"), ("audi.avisa.es", "google_ads"),
    ("skoda.avisa.es", "google_ads"), ("www.hispalauto.com", "google_ads"), ("www.cartujamotor.com", "google_ads"),
    ("www.grupoavisa.com", "google_ads"), ("grupoavisa.com", "google_ads"), ("electricos.grupoavisa.com", "google_ads"),
    ("hispalauto.websparksite-es.dealerk.com", "google_ads"), ("AVISA-SKODA.websparksite-es.dealerk.com", "google_ads"),
    ("Carwow", "otros"), ("Coches.net", "otros"), ("AiVORA", "otros"), ("Llamar", "otros"), ("Contact Center", "otros"),
    ("MARCA", "otros"), ("Visita", "otros"), ("Recuperación", "otros"), ("otros", "otros"), ("", "otros"),
    ("fakegrupoavisa.com", "otros"), ("grupoavisa.com.example", "otros")])
def test_canal_de_cada_origen(origen, canal):
    assert ref.cargar().canal(origen, cc.cargar()) == canal


def test_listas_de_webs_en_la_configuracion(tmp_path):
    from test_panel import FICTICIO
    c = cc.cargar()
    assert "*.grupoavisa.com" in c.gads_patrones and "audi.avisa.es" in c.gads_origenes
    f = tmp_path / "c.yaml"
    f.write_text(FICTICIO, encoding="utf-8")
    assert not cc.cargar(f).es_google_ads("electricos.grupoavisa.com")        # otro concesionario: nada por defecto
    f.write_text(FICTICIO + "\ngoogle_ads:\n  origenes: [web.example]\n  patrones: '*.example'\n", encoding="utf-8")
    with pytest.raises(cc.ErrorConfiguracion, match="patrones"):
        cc.cargar(f)


# ================================================================== el script

LEADS_CAB = ["ID", "ID de Registro", "Nombre", "Teléfono", "Origen", "Detalle campaña", "Tipo de vehículo solicitado",
             "Fecha Lead", "Id negociación creada", "Resultado última actividad", "Estado", "Motivo fracaso",
             "Código postal", "Sede", "Equipo"]
FB = "VW [VN][2026] Golf noviembre"
# (id del lead, id del cliente, origen, campaña, fecha)
LEADS = [
    ("L1", "CLI-7781", "Facebook", FB, "02/11/2026"),
    ("L2", "CLI-7781", "Recuperación", "", "12/11/2026"),          # → Facebook, con la campaña del primero
    ("L3", "CLI-9000", "volkswagen.avisa.es", "", "03/11/2026"),
    ("L4", "CLI-9000", "Carwow", "", "05/11/2026"),
    ("L5", "CLI-9000", "Recuperación", "", "13/11/2026"),          # → la web: el primer lead del cliente
    ("L6", "CLI-5555", "Recuperación", "", "10/11/2026"),          # sin lead anterior: se queda
    ("L7", "CLI-6666", "Recuperación", "", "04/11/2026"),          # su lead es posterior: tampoco
    ("L8", "CLI-6666", "Facebook", FB, "09/11/2026"),
    ("L9", "", "Recuperación", "", "09/11/2026"),                  # sin identificador del cliente
    ("L10", "CLI-1", "audi.avisa.es", "", "03/11/2026"),
    ("L11", "CLI-2", "electricos.grupoavisa.com", "", "03/11/2026"),
    ("L12", "CLI-3", "Visita", "", "03/11/2026"),
    ("L13", "CLI-4", "Google Ads", "", "03/11/2026"),
]


def _exportacion(tmp_path, leads=LEADS, cab=LEADS_CAB):
    ruta = tmp_path / "leads.csv"
    filas = [[i, cli, "Ana Pérez", "600123456", o, camp, "Nuevo", f, "", "", "", "", "", "Sevilla", "VN"]
             for i, cli, o, camp, f in leads]
    quitar = [n for n, c in enumerate(LEADS_CAB) if c not in cab]
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, delimiter=";").writerows([[c for n, c in enumerate(r) if n not in quitar]
                                                 for r in [LEADS_CAB, *filas]])
    return str(ruta)


NEGS_CAB = ["ID Origen Lead", "Estado", "Fecha Negociación", "Fecha de cierre", "Tipo negociación", "Modelo", "Sede",
            "Equipo", "Origen Negociación"]
NEGS = [("L2", "Cerrada / Vendido", "13/11/2026", "20/11/2026", "Recuperación"),     # → Facebook
        ("L6", "En curso", "11/11/2026", "", "Recuperación"),                         # sin enlazar
        ("L10", "En curso", "04/11/2026", "", "audi.avisa.es")]


def _negociaciones(tmp_path):
    ruta = tmp_path / "negociaciones.csv"
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, delimiter=";").writerows([NEGS_CAB, *[[i, e, a, c, "Nuevo", "Golf", "Sevilla", "VN", o]
                                                             for i, e, a, c, o in NEGS]])
    return str(ruta)


def _origenes(texto: str) -> dict[str, int]:
    salida: dict[str, int] = {}
    for f in csv.DictReader(texto.splitlines()):
        salida[f["origen"]] = salida.get(f["origen"], 0) + int(f.get("leads") or f.get("n"))
    return salida


def test_recuperacion_enlazada_y_sin_enlazar_y_webs_del_grupo(tmp_path, capsys, wa):  # noqa: F811
    salida, semana = tmp_path / "walcu_semanal.csv", tmp_path / "negs.csv"
    assert wa.main([_exportacion(tmp_path), str(salida), "--negociaciones", _negociaciones(tmp_path),
                    "--negociaciones-semana", str(semana)]) == 0
    texto, registro = salida.read_text(encoding="utf-8"), capsys.readouterr().out
    assert _origenes(texto) == {"Facebook": 3, "volkswagen.avisa.es": 2, "Carwow": 1, "Recuperación": 3,
                                "audi.avisa.es": 1, "electricos.grupoavisa.com": 1, "otros": 1, "Google Ads": 1}
    fb = [f for f in csv.DictReader(texto.splitlines()) if f["origen"] == "Facebook"]
    assert {f["campana"] for f in fb} == {FB}                       # la recuperación, con la campaña del original
    assert ("Canal de los leads que cuentan: Meta 3, Google Ads 5 (de ellos, de otras webs del grupo: 2), otros 5. "
            "Recuperación: 5 leads; enlazados con un lead anterior del mismo cliente: 2 (a Meta 1, a Google Ads 1, "
            "a otros 0); sin enlazar: 3 (se quedan en otros).") in registro
    # Las negociaciones de Recuperación, por el lead del que salen
    assert _origenes(semana.read_text(encoding="utf-8")) == {"Facebook": 2, "Recuperación": 1, "audi.avisa.es": 1}
    assert "De Recuperación: 1 con el canal de su lead original, 1 sin enlazar." in registro
    # Ni el identificador del cliente ni su clave seudonimizada salen en ningún sitio
    for t in (texto, semana.read_text(encoding="utf-8"), registro):
        assert "CLI-" not in t and "Pérez" not in t and "600123456" not in t
        assert not re.search(r"[0-9a-f]{32,}", t)


def test_la_clave_del_cliente_cambia_en_cada_ejecucion_y_no_se_guarda(wa):  # noqa: F811
    a, b = (wa.Agregador(wa.cargar_config(), cc.cargar()) for _ in range(2))
    assert a.clave_cliente("CLI-7781") == a.clave_cliente(" cli-7781 ") != b.clave_cliente("CLI-7781")
    assert "CLI" not in a.clave_cliente("CLI-7781") and a.clave_cliente("") is None
    leads = [{"origen": "Facebook", "campana": FB, "fecha": "02/11/2026", "_cliente": a.clave_cliente("X")},
             {"origen": "Recuperación", "campana": "", "fecha": "05/11/2026", "_cliente": a.clave_cliente("X")}]
    a.recuperar(leads)
    assert all("_cliente" not in lead for lead in leads) and leads[1]["origen"] == "Facebook"


def test_sin_identificador_del_cliente_ninguna_se_enlaza(tmp_path, capsys, wa):  # noqa: F811
    cab = [c for c in LEADS_CAB if c != "ID de Registro"]
    salida = tmp_path / "w.csv"
    assert wa.main([_exportacion(tmp_path, cab=cab), str(salida)]) == 0
    registro = capsys.readouterr().out
    assert _origenes(salida.read_text())["Recuperación"] == 5
    assert "enlazados con un lead anterior del mismo cliente: 0" in registro
    assert "no trae el identificador del cliente" in registro


# ================================================================== B. sedes

def test_lead_de_sede_excluida_solo_cuenta_con_negociacion_de_la_marca_en_otra_sede(tmp_path, capsys, wa):  # noqa: F811
    cab = ["ID", "Origen", "Detalle campaña", "Tipo de vehículo solicitado", "Fecha Lead", "Id negociación creada",
           "Resultado última actividad", "Estado", "Motivo fracaso", "Código postal", "Sede", "Equipo"]
    leads = [("C1", "Cartuja Motor"),      # negociación de un Volkswagen en otra sede: cuenta
             ("C2", "Cartuja Motor"),      # su negociación, en Cartuja Motor: fuera
             ("C3", "Cartuja Motor"),      # negociación en otra sede, pero de un coche de otra marca: fuera
             ("C4", "CARTUJA MOTOR VN"),   # sin negociación: fuera
             ("S1", "Sevilla")]            # sede propia: cuenta
    ruta = tmp_path / "leads.csv"
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, delimiter=";").writerows([cab, *[[i, "Facebook", FB, "Nuevo", "10/11/2026", "", "", "", "", "",
                                                          sede, "VN"] for i, sede in leads]])
    negs = tmp_path / "negs.csv"
    with negs.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, delimiter=";").writerows([
            ["ID Origen Lead", "Estado", "Fecha de cierre", "Tipo negociación", "Modelo", "Sede", "Equipo"],
            ["C1", "En curso", "", "Nuevo", "Golf", "Dos Hermanas", "VN"],
            ["C2", "En curso", "", "Nuevo", "Golf", "Cartuja Motor", "VN"],
            ["C3", "En curso", "", "Nuevo", "Škoda Fabia", "Avisa Sevilla", "VN"],
            ["S1", "En curso", "", "Nuevo", "Golf", "Sevilla", "VN"]])
    salida = tmp_path / "w.csv"
    assert wa.main([str(ruta), str(salida), "--negociaciones", str(negs)]) == 0
    f = next(iter(csv.DictReader(salida.read_text().splitlines())))
    assert (f["leads"], f["citas"]) == ("2", "2")
    registro = capsys.readouterr().out
    assert "de sedes excluidas, por la sede (no cuentan): 3, salvo 1 con negociación de la marca" in registro
    assert "de coches de otra marca 1" in registro
    # Sin la exportación de negociaciones no se sabe: los cuatro de Cartuja Motor, fuera
    assert wa.main([str(ruta), str(tmp_path / "x.csv")]) == 0
    assert "por la sede (no cuentan): 4, salvo 0" in capsys.readouterr().out
