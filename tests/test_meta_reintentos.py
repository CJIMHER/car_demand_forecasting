"""Reintentos y relleno automático de la descarga de Meta (hito 1b, canales-pestanas, parte C). Sin red: respuestas
simuladas."""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import json

from alertas import motor
from ingesta import conectores as cx
from ingesta import meta
from ingesta.concesionario import cargar as cargar_concesionario
from test_alertas import alertas, anotar
from test_conectores import ENTORNO_META, Bucket, Red, _fila_meta, esperas, http

HOY = date(2026, 11, 23)                 # lunes: la descarga del domingo 22 falló
INSIGHTS = "https://graph.facebook.com/v24.0/act_1234/insights?level="
# El error del domingo (tal como lo da Meta: HTTP 400, código 2)
def domingo():
    return http(400, {"error": {"message": "(#2) Service temporarily unavailable", "type": "OAuthException",
                                "is_transient": True, "code": 2, "fbtrace_id": "x"}})


def _bien(dia="2026-11-22"):
    return [(INSIGHTS + "campaign", [{"data": [_fila_meta(dia)]}]), (INSIGHTS + "adset", [{"data": []}]),
            (INSIGHTS + "ad", [{"data": []}])]


def _ejecutar(pg, monkeypatch, red, hoy=HOY):
    monkeypatch.setattr(cx, "_urlopen", red)
    monkeypatch.setattr(meta, "hoy_madrid", lambda: hoy)
    lista, dormir = esperas()
    return meta.ejecutar(entorno=ENTORNO_META, subir=Bucket(), dormir=dormir), lista


def test_el_error_del_domingo_se_reintenta(pg, monkeypatch):
    rutas = _bien()
    rutas[0] = (INSIGHTS + "campaign", [domingo(), http(503, {}), {"data": [_fila_meta("2026-11-22")]}])
    r, lista = _ejecutar(pg, monkeypatch, Red(rutas))
    assert r == 0 and lista == [60, 180]                                # espera creciente
    assert pg.execute("SELECT estado FROM fuentes_estado").fetchone() == ("ok",)
    assert pg.execute("SELECT count(*) FROM campanas_meta_dia").fetchone() == (1,)


def test_otros_errores_pasajeros_de_meta(pg, monkeypatch):
    for error in ({"message": "x", "code": 1}, {"message": "x", "code": 341}, {"message": "x", "code": 99, "is_transient": True},
                  {"message": "Please try again later", "code": 99}):
        assert meta.es_limite(400, {"error": error}), error
    assert not meta.es_limite(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})


def test_tras_cinco_intentos_anota_los_dias_que_faltan_y_avisa(pg, monkeypatch):
    anotar(pg, "meta", "descarga", "ok", HOY - timedelta(days=2), desde="2026-11-15", hasta="2026-11-21")
    red = Red([(INSIGHTS + "campaign", [domingo() for _ in range(5)])])
    r, lista = _ejecutar(pg, monkeypatch, red)
    assert r == 1 and len(red.peticiones) == 5
    assert lista == [60, 180, 420, 900] and sum(lista) <= 30 * 60       # unos 26 minutos
    detalle = pg.execute("SELECT detalle FROM fuentes_estado WHERE dia = %s", (HOY,)).fetchone()[0]
    assert (detalle["faltan_desde"], detalle["faltan_hasta"]) == ("2026-11-22", "2026-11-22")
    assert "ENTORNO" not in json.dumps(detalle) and "token" not in json.dumps(detalle).lower()
    conc = cargar_concesionario()
    motor.evaluar(pg, HOY, conc, [x for x in motor.cargar_reglas()[1] if x.id == "fuente_caida"])
    a = {x["clave"]: x for x in alertas(pg, dia=HOY)}["descarga|meta"]
    assert a["texto"].startswith("Meta, sin datos tras los reintentos: faltan los días del 22/11 al 22/11")
    assert "make meta-descargar DESDE=2026-11-22" in a["texto"] and a["rol"] == "tecnico"


def test_sin_dias_que_faltan_no_avisa(pg, monkeypatch):
    # Una descarga a mano de hoy ya bajó hasta ayer; la siguiente falla: nada que avisar
    anotar(pg, "meta", "descarga", "ok", HOY, desde="2026-11-16", hasta="2026-11-22")
    r, _ = _ejecutar(pg, monkeypatch, Red([(INSIGHTS + "campaign", [domingo() for _ in range(5)])]))
    assert r == 1
    conc = cargar_concesionario()
    motor.evaluar(pg, HOY, conc, [x for x in motor.cargar_reglas()[1] if x.id == "fuente_caida"])
    assert "descarga|meta" not in {x["clave"] for x in alertas(pg, dia=HOY)}


def _desde(red) -> str:
    q = parse_qs(urlparse(red.peticiones[0].full_url).query)
    return json.loads(q["time_range"][0])["since"]


def test_cada_descarga_baja_los_ultimos_7_dias_y_rellena_lo_que_falto(pg, monkeypatch):
    # Sin fallos: los últimos 7 días
    red = Red(_bien())
    assert _ejecutar(pg, monkeypatch, red)[0] == 0 and _desde(red) == "2026-11-16"
    # Tres días después, con dos descargas fallidas entre medias: sigue siendo de 7 días (el hueco cabe)
    red = Red(_bien("2026-11-25"))
    assert _ejecutar(pg, monkeypatch, red, HOY + timedelta(days=3))[0] == 0 and _desde(red) == "2026-11-19"
    # Diez días sin bajar: empieza en el primer día sin datos
    red = Red(_bien("2026-12-05"))
    assert _ejecutar(pg, monkeypatch, red, HOY + timedelta(days=13))[0] == 0 and _desde(red) == "2026-11-26"
    # Un hueco de más de 31 días: como mucho 31 días atrás (el resto, con make meta-descargar)
    red = Red(_bien("2027-02-01"))
    assert _ejecutar(pg, monkeypatch, red, date(2027, 2, 2))[0] == 0 and _desde(red) == "2027-01-02"


def test_make_meta_descargar():
    texto = open("Makefile", encoding="utf-8").read()
    assert "meta-descargar: ##" in texto and "python -m ingesta.meta --desde $(DESDE)" in texto
