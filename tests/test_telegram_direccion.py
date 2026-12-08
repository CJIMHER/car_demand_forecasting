"""Mensajes de Telegram para Dirección: plantillas (resumen semanal, cierre de mes, aviso puntual y /resumen) con datos
sintéticos, el límite de un aviso al día, la no repetición mientras un indicador siga en rojo y /resumen solo en el
chat de Dirección. Nunca se llama a Telegram (tests/conftest.py)."""

from __future__ import annotations

import dataclasses
import io
import json
import re
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

from alertas import comando_resumen as cr
from alertas import mensajes_direccion as md
from alertas import resumen_direccion as rd
from analitica import direccion as ad
from ingesta import direccion as idir
from ingesta import telegram
from test_direccion import CFG, MESES_2026, _fila, _meses, _ms_avisos, _par

RAIZ = Path(__file__).resolve().parent.parent
URL = "https://panel.example.invalid/direccion"
ENTORNO = {"TELEGRAM_CHAT_DIRECCION": "-100dir", "TELEGRAM_CHAT_ID": "-100tec", "PANEL_DOMINIO": "panel.example.invalid"}
CIRCULOS = {"🟢", "🟡", "🔴"}
MARTES = date(2026, 12, 8)
LUNES = date(2026, 12, 7)


class Telegram:
    def __init__(self):
        self.enviados = []

    def __call__(self, texto, chat_id=None):
        self.enviados.append((texto, chat_id))
        return 1


class Etiquetas(HTMLParser):
    """Comprueba que el HTML solo lleva las etiquetas de Telegram y que están cerradas."""

    def __init__(self):
        super().__init__()
        self.abiertas, self.usadas = [], set()

    def handle_starttag(self, tag, attrs):
        self.abiertas.append(tag)
        self.usadas.add(tag)

    def handle_endtag(self, tag):
        assert self.abiertas and self.abiertas.pop() == tag, tag


def _reglas_comunes(texto: str, maximo: int = 12, con_enlace: bool = True) -> list[str]:
    """Las reglas de todos los mensajes: líneas, VN y VO por separado, semáforo, sin fórmulas y el enlace al final."""
    lineas = texto.splitlines()
    assert 1 < len(lineas) <= maximo, texto
    p = Etiquetas()
    p.feed(texto)
    p.close()
    assert not p.abiertas and p.usadas <= {"b", "i", "a"}
    assert not any("VN" in x and "VO" in x for x in lineas[1:]), texto           # VN y VO, cada uno en su línea
    # Los únicos símbolos fuera del texto normal son los círculos del semáforo
    assert {c for c in texto if ord(c) > 0x2FFF} <= CIRCULOS, texto
    for jerga in ("ROI", "÷", " = ", "×", "posterior", "Poisson", "percentil"):
        assert jerga not in texto, jerga
    if con_enlace:
        assert f'<a href="{URL}">' in lineas[-1]
    assert lineas[-1].startswith("Datos hasta el ")
    return lineas


def _foto(ms=None, **kw) -> md.Foto:
    return md.foto_de(ms or _ms_avisos(), _par(), CFG, url=kw.pop("url", URL), **kw)


# ================================================================== plantillas

def test_resumen_semanal_con_datos_sinteticos():
    lineas = _reglas_comunes(md.situacion(_foto()))
    # La primera línea es la conclusión: cómo va cada tipo y cuántas cosas hay que decidir
    assert lineas[0] == "VN no llega al objetivo a este ritmo; VO va camino del objetivo. 3 cosas que decidir."
    vn = [x for x in lineas if x.startswith("<b>VN</b>")]
    assert vn == ["<b>VN</b> 🔴 Ventas de diciembre: 0 de 8; se esperan 5 (16 % de llegar)"]
    # Cada cifra frente a su objetivo o presupuesto, y el retorno como euros que vuelven
    dinero = lineas[lineas.index(vn[0]) + 1]
    assert dinero.startswith("🔴 Gasto del año: 67.486 € de 55.000 €")
    assert re.search(r"cada euro de marketing devuelve \d+,\d €", dinero)
    # Qué decidir: como mucho tres, cada uno con quién lo lleva
    i = lineas.index("<b>Qué decidir</b>")
    decisiones = lineas[i + 1:-1]
    assert len(decisiones) == 3
    assert all(x.startswith("🔴 ") and re.search(r"→ <b>(Marketing|Ventas|Dirección)</b>$", x) for x in decisiones)
    assert "Meta VO: cada euro devuelve 1,2 € en los 3 últimos meses." in decisiones[2]


def test_cierre_de_mes_con_datos_sinteticos():
    ms = _ms_avisos()
    hasta_nov = ad.Meses(date(2026, 11, 30), [f for f in ms.de.values() if f["mes"] < date(2026, 12, 1)])
    texto = md.cierre(_foto(hasta_nov), date(2026, 12, 1))
    lineas = _reglas_comunes(texto)
    assert lineas[0] == "Noviembre: VN se queda lejos del objetivo (6 de 8); VO cumple el objetivo (6 de 5)."
    assert lineas[1].startswith("<b>VN</b> 🔴 Ventas: 6 de 8 · ") and " gasto: " in lineas[1]
    # El dato del mes, solo como información (sin semáforo); lo que funcionó y lo que no, con los 3 últimos meses
    assert lineas[2].startswith("En noviembre, cada euro devolvió: Meta ") and not CIRCULOS & set(lineas[2])
    assert any(x.startswith("<b>VO</b> 🟢 Ventas: 6 de 5") for x in lineas)
    assert any(x.startswith("<b>Funcionó</b> (3 últimos meses): ") for x in lineas)
    assert "<b>No funcionó</b> (3 últimos meses): Meta en VO (cada euro devuelve 1,2 €)." in lineas
    i = lineas.index("<b>Propuesta para diciembre</b>")
    propuestas = lineas[i + 1:-1]
    assert [x[:3] for x in propuestas] == ["VN:", "VO:"]
    assert all(re.search(r"→ <b>(Marketing|Ventas|Dirección)</b>$", x) for x in propuestas)
    assert not any("no está completo" in x for x in lineas)
    # Con el mes a medias, se dice; y sigue sin pasar de 12 líneas
    a_medias = ad.Meses(date(2026, 11, 20), list(hasta_nov.de.values()))
    lineas = _reglas_comunes(md.cierre(_foto(a_medias), date(2026, 12, 1)))
    assert "<i>Datos hasta el 20-11: el mes aún no está completo.</i>" in lineas


def test_cierre_sin_datos_del_mes():
    ms = _ms_avisos()
    viejo = ad.Meses(date(2026, 9, 30), [f for f in ms.de.values() if f["mes"] < date(2026, 10, 1)])
    assert md.cierre(_foto(viejo), date(2026, 12, 1)) is None


def test_aviso_puntual_con_datos_sinteticos():
    f = _foto()
    gasto = next(a for a in f.avisos if a.indicador == "gasto:VN")
    lineas = _reglas_comunes(md.puntual(f, gasto))
    assert lineas[0] == "🔴 VN: el gasto del año va un 23 % por encima del presupuesto (67.486 € de 55.000 €)."
    assert lineas[1] == ("Qué hacer: Revisar qué campañas se llevan el gasto de más o ajustar el presupuesto. "
                         "→ <b>Dirección</b>")
    assert lineas[2].startswith("<b>VN</b>: ventas de diciembre, 0 de 8 · gasto del año, 67.486 € de 55.000 €")
    assert lineas[3].startswith("<b>VO</b>: ")


def test_avisos_de_stock_y_del_motor_y_texto_escapado():
    motor = [{"regla": "meta_c", "clave": "x", "tipo": "VN", "texto": "Campaña <Polo> & cía sin leads"}]
    f = _foto(motor=motor, stock_vo={"n": 4, "maximo": 210, "fecha": "06-12", "dia": date(2026, 12, 6)})
    stock = next(a for a in f.avisos if a.indicador == "stock_vo:VO")
    assert md.linea_aviso(stock) == ("🔴 VO: 4 coches llevan más de 90 días en stock (el que más, 210). Revisar su "
                                     "precio o pedir una campaña. → <b>Ventas</b>")
    del_motor = next(a for a in f.avisos if a.clave == "motor_meta_c")
    assert del_motor.indicador is None                     # el motor avisa por su cuenta: no hay aviso puntual
    assert "Campaña &lt;Polo&gt; &amp; cía sin leads" in md.linea_aviso(del_motor)


def test_sin_dominio_no_hay_enlace_y_el_limite_de_lineas():
    f = _foto(url=None)
    lineas = _reglas_comunes(md.situacion(f), con_enlace=False)
    assert lineas[-1] == "Datos hasta el 06-12."
    corto = dataclasses.replace(f, cfg=dataclasses.replace(CFG, maximo_lineas=5))
    lineas = md.situacion(corto).splitlines()
    assert len(lineas) == 5 and lineas[-1] == "Datos hasta el 06-12."


def test_nada_que_decidir():
    texto = md.situacion(dataclasses.replace(_foto(), avisos=[]))
    assert texto.splitlines()[0].endswith("Nada que decidir.")
    assert "Qué decidir" not in texto


def test_cada_euro_devuelve():
    assert md.devuelve(1.78) == "2,8 €" and md.devuelve(0.18) == "1,2 €" and md.devuelve(None) == "—"
    assert md.devuelve(-1.0) == "0,0 €"


# ================================================================== envíos

def _cargar(pg, ms: ad.Meses | None = None):
    ms = ms or _ms_avisos()
    for f in ms.de.values():
        cols = list(idir.COLUMNAS)
        pg.execute(f"INSERT INTO panel_direccion_mes (dia, origen, {', '.join(cols)}) VALUES (%s, 'real', "
                   f"{', '.join(['%s'] * len(cols))})", (ms.corte, *(f[c] for c in cols)))


def _salidas(pg):
    return pg.execute("SELECT fecha, que, destino, estado, alertas FROM alertas_salida ORDER BY id").fetchall()


def test_un_aviso_al_dia_sin_repetirlo_mientras_siga_en_rojo(pg, monkeypatch):
    _cargar(pg)
    tg = Telegram()
    res = rd.diario(pg, MARTES, ENTORNO, tg)
    assert res == {"aviso": "enviado (quedan 2 para otro día)"}
    assert len(tg.enviados) == 1 and tg.enviados[0][1] == "-100dir"
    assert tg.enviados[0][0].startswith("🔴 VN: 16 % de llegar")             # el de más euros en juego
    # Como mucho uno al día
    assert rd.diario(pg, MARTES, ENTORNO, tg)["aviso"] == "2 en rojo sin avisar: ya se envió el aviso de hoy"
    assert len(tg.enviados) == 1
    # Los días siguientes, los demás; después, nada (siguen en rojo, ya avisados)
    rd.diario(pg, date(2026, 12, 9), ENTORNO, tg)
    rd.diario(pg, date(2026, 12, 10), ENTORNO, tg)
    assert rd.diario(pg, date(2026, 12, 11), ENTORNO, tg)["aviso"] == "ningún indicador nuevo en rojo"
    assert [s[4] for s in _salidas(pg)] == [[{"indicador": "ventas:VN"}], [{"indicador": "gasto:VN"}],
                                            [{"indicador": "canal:meta:VO"}]]
    assert {s[1] for s in _salidas(pg)} == {"aviso_direccion"}
    # Las ventas de VN salen del rojo un día y vuelven a entrar: se avisa otra vez
    real = md.foto

    def sin_ventas(pg_, entorno=None):
        f = real(pg_, entorno)
        return dataclasses.replace(f, avisos=[a for a in f.avisos if a.indicador != "ventas:VN"])

    monkeypatch.setattr(md, "foto", sin_ventas)
    assert rd.diario(pg, date(2026, 12, 12), ENTORNO, tg)["aviso"] == "ningún indicador nuevo en rojo"
    monkeypatch.setattr(md, "foto", real)
    assert rd.diario(pg, date(2026, 12, 13), ENTORNO, tg)["aviso"] == "enviado"
    assert tg.enviados[-1][0].startswith("🔴 VN: 16 % de llegar")
    estados = pg.execute("SELECT fecha, estado FROM direccion_indicador_estado WHERE indicador = 'ventas:VN' "
                         "ORDER BY fecha").fetchall()
    assert [e for _, e in estados] == ["rojo"] * 4 + ["normal", "rojo"]


def test_el_resumen_semanal_cuenta_como_avisado(pg):
    _cargar(pg)
    tg = Telegram()
    res = rd.diario(pg, LUNES, ENTORNO, tg)
    assert res == {"semanal": "enviado", "aviso": "ningún indicador nuevo en rojo"}
    assert len(tg.enviados) == 1
    _reglas_comunes(tg.enviados[0][0])
    (_, que, destino, estado, alertas), = _salidas(pg)
    assert (que, destino, estado) == ("resumen", "direccion", "enviado")
    assert [a["indicador"] for a in alertas] == ["ventas:VN", "gasto:VN", "canal:meta:VO"]
    # Una vez por día; con --forzar, otra
    assert rd.diario(pg, LUNES, ENTORNO, tg)["semanal"] == "ya se envió hoy"
    assert rd.diario(pg, LUNES, ENTORNO, tg, forzar=("semanal",))["semanal"] == "enviado"
    # Sin chat de Dirección, al del técnico con el destinatario delante
    tg2 = Telegram()
    rd.diario(pg, LUNES, {"TELEGRAM_CHAT_ID": "-100tec"}, tg2, forzar=("semanal",))
    assert tg2.enviados[0][0].startswith("[Para dirección] VN ") and tg2.enviados[0][1] == "-100tec"


def test_cierre_de_mes_el_dia_1(pg):
    ms = _ms_avisos()
    _cargar(pg, ad.Meses(date(2026, 11, 30), [f for f in ms.de.values() if f["mes"] < date(2026, 12, 1)]))
    tg = Telegram()
    res = rd.diario(pg, date(2026, 12, 1), ENTORNO, tg)                        # martes 1
    assert res["cierre"] == "enviado" and "semanal" not in res
    assert tg.enviados[0][0].startswith("Noviembre: ")
    assert rd.diario(pg, date(2026, 12, 1), ENTORNO, tg)["cierre"] == "ya se envió hoy"
    assert "cierre" not in rd.diario(pg, date(2026, 12, 2), ENTORNO, tg)


def test_sin_datos_ni_mensajes_y_sin_telegram_no_anota(pg, capsys):
    tg = Telegram()
    assert rd.diario(pg, LUNES, ENTORNO, tg) == {"dirección": "sin datos de Dirección: sin mensajes"}
    _cargar(pg)
    res = rd.diario(pg, LUNES, ENTORNO, tg, sin_telegram=True)
    assert res["semanal"] == "sin enviar (--sin-telegram)" and not tg.enviados
    assert "iría al chat de direccion" in capsys.readouterr().out
    assert not _salidas(pg)
    assert pg.execute("SELECT count(*) FROM direccion_indicador_estado").fetchone()[0] == 0


# ================================================================== /resumen

def _mensaje(uid, chat, texto, cuando=datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "text": texto, "date": int(cuando.timestamp())}}


class Buzon:
    def __init__(self, *lotes):
        self.lotes, self.offsets = list(lotes), []

    def __call__(self, offset=None):
        self.offsets.append(offset)
        return self.lotes.pop(0) if self.lotes else []


AHORA = datetime(2026, 12, 8, 10, 2, tzinfo=timezone.utc)


def test_resumen_solo_contesta_en_el_chat_de_direccion(pg):
    _cargar(pg)
    tg = Telegram()
    buzon = Buzon([_mensaje(10, -100999, "/resumen"), _mensaje(11, -100, "hola"), _mensaje(12, -100, "/resumenes")],
                  [_mensaje(13, -100, "/resumen@cdf_bot"), _mensaje(14, -100, "/resumen")])
    entorno = {**ENTORNO, "TELEGRAM_CHAT_DIRECCION": "-100"}
    assert cr.atender(pg, MARTES, entorno, buzon, tg, AHORA) == ""          # otro chat, o no es /resumen
    assert not tg.enviados
    assert cr.atender(pg, MARTES, entorno, buzon, tg, AHORA) == "/resumen contestado: enviado"
    assert len(tg.enviados) == 1 and tg.enviados[0][1] == "-100"            # una respuesta, en el chat de Dirección
    _reglas_comunes(tg.enviados[0][0])
    assert buzon.offsets == [None, 13]
    cr.atender(pg, MARTES, entorno, buzon, tg, AHORA)
    assert buzon.offsets == [None, 13, 15] and len(tg.enviados) == 1
    # Solo el número, si era /resumen y si venía de Dirección: ni textos ni chats
    assert pg.execute("SELECT update_id, comando, en_chat_direccion FROM telegram_actualizacion "
                      "ORDER BY update_id").fetchall() == [(10, "resumen", False), (11, None, True), (12, None, True),
                                                           (13, "resumen", True), (14, "resumen", True)]
    assert [s[1] for s in _salidas(pg)] == ["comando"]


def test_resumen_antiguo_desactivado_o_sin_chat(pg):
    _cargar(pg)
    tg = Telegram()
    entorno = {**ENTORNO, "TELEGRAM_CHAT_DIRECCION": "-100"}
    viejo = Buzon([_mensaje(1, -100, "/resumen", cuando=datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc))])
    assert cr.atender(pg, MARTES, entorno, viejo, tg, AHORA) == "" and not tg.enviados
    # Desactivado en la configuración, o sin chat de Dirección: ni se consulta Telegram
    def nunca(offset=None):
        raise AssertionError("no debía consultar Telegram")
    apagado = dataclasses.replace(CFG, telegram={**CFG.telegram, "comando_resumen": {
        **CFG.telegram["comando_resumen"], "activo": False}})
    assert cr.atender(pg, MARTES, entorno, nunca, tg, AHORA, cfg=apagado) == ""
    assert cr.atender(pg, MARTES, {"TELEGRAM_CHAT_ID": "-100tec"}, nunca, tg, AHORA) == ""


def test_resumen_sin_datos(pg):
    tg = Telegram()
    buzon = Buzon([_mensaje(1, -100, "/resumen")])
    cr.atender(pg, MARTES, {"TELEGRAM_CHAT_DIRECCION": "-100"}, buzon, tg, AHORA)
    assert tg.enviados == [("Sin datos de Dirección todavía.", "-100")]


# ================================================================== Telegram, tareas y configuración

class Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_html_y_lectura_de_mensajes(monkeypatch):
    peticiones = []

    def red(peticion, timeout):
        peticiones.append(peticion)
        if "getUpdates" in peticion.full_url:
            return Respuesta(json.dumps({"ok": True, "result": [{"update_id": 5}, "basura"]}).encode())
        return Respuesta(b'{"ok": true}')

    monkeypatch.setattr(telegram, "_urlopen", red)
    telegram.enviar("<b>hola</b>", token="T0K", chat_id="-1", formato="HTML")
    assert b"parse_mode=HTML" in peticiones[0].data
    assert telegram.actualizaciones(token="T0K", offset=5) == [{"update_id": 5}]
    assert "offset=5" in peticiones[1].full_url and "getUpdates" in peticiones[1].full_url

    def rechazo(peticion, timeout):
        raise OSError("bot T0K caído")

    monkeypatch.setattr(telegram, "_urlopen", rechazo)
    with pytest.raises(telegram.ErrorTelegram) as e:
        telegram.actualizaciones(token="T0K")
    assert "T0K" not in str(e.value)


def test_tareas_programadas_y_configuracion():
    tarea = (RAIZ / "infra/jobs/tarea.sh").read_text()
    crontab = (RAIZ / "infra/jobs/crontab").read_text().splitlines()
    assert "python -m alertas.resumen_direccion" in tarea and "python -m alertas.comando_resumen" in tarea
    assert "15 9 * * * cdf /app/infra/jobs/tarea.sh alertas" in crontab
    assert "*/5 * * * * cdf /app/infra/jobs/tarea.sh comandos" in crontab
    assert "PANEL_DOMINIO" in (RAIZ / "infra/jobs/exportar_entorno.sh").read_text()
    assert CFG.maximo_lineas == 12 and CFG.telegram["avisos_puntuales"]["maximo_al_dia"] == 1
    # Ninguna cifra de negocio ni texto de los mensajes en el código
    codigo = "".join((RAIZ / f).read_text() for f in ("alertas/mensajes_direccion.py", "alertas/resumen_direccion.py",
                                                      "alertas/comando_resumen.py"))
    for texto in ("Qué decidir", "Funcionó", "Propuesta para", "🔴", "Abrir Dirección", "Nada que decidir"):
        assert texto not in codigo, texto


# ---- cierre de mes coherente: la misma ventana (3 últimos meses) para juzgar y para proponer

NOV = date(2026, 11, 30)


def _cierre(extra) -> list[str]:
    ms = _meses({}, corte=NOV, extra=extra)
    ms = ad.Meses(NOV, [f for f in ms.de.values() if f["mes"] < date(2026, 12, 1)])
    return _reglas_comunes(md.cierre(_foto(ms), date(2026, 12, 1)))


def _linea(lineas, inicio):
    return next(x for x in lineas if x.startswith(inicio))


def test_cierre_canal_sin_ventas_en_el_mes_pero_bueno_en_tres_meses():
    sep, octu, nov = MESES_2026[-3:]
    lineas = _cierre([_fila(sep, "meta", "VN", 1000, 8, 5), _fila(octu, "meta", "VN", 1000, 8, 5),
                      _fila(nov, "meta", "VN", 1000, 3, 0)])
    # El mes: Meta VN no devolvió nada (dato), pero en los 3 últimos meses funciona
    assert "Meta 0,0 €" in _linea(lineas, "En noviembre, cada euro devolvió")
    assert "Meta en VN" in _linea(lineas, "<b>Funcionó</b>")
    assert "Meta" not in _linea(lineas, "<b>No funcionó</b>")
    vn = _linea(lineas, "VN: ")
    assert "pararlo" not in vn and "revisar Meta" not in vn


def test_cierre_no_propone_invertir_en_lo_que_no_funciono():
    sep, octu, nov = MESES_2026[-3:]
    extra = []
    for m in (sep, octu, nov):     # VO: Google Ads sin ventas y Meta con una sola, gastando: ninguno funciona
        extra += [_fila(m, "google_ads", "VO", 1000, 2, 0), _fila(m, "meta", "VO", 1000, 3, 1 if m == nov else 0)]
    lineas = _cierre(extra)
    malo = _linea(lineas, "<b>No funcionó</b>")
    assert "Google Ads en VO" in malo and "Meta en VO" in malo
    vo = _linea(lineas, "VO: ")
    assert "invertir" not in vo and "repasar las negociaciones abiertas" in vo
    # Y en general: un canal que sale en «No funcionó» nunca aparece en una propuesta de invertir
    for linea in (x for x in lineas if " invertir unos " in x):
        tipo = linea[:2]
        assert not any(f"{c} en {tipo}" in malo and f"más en {c}" in linea for c in ("Meta", "Google Ads"))


def test_cierre_la_propuesta_de_invertir_dice_cuanto_devuelve_el_canal():
    sep, octu, nov = MESES_2026[-3:]
    extra = []
    for m in (sep, octu, nov):     # VN lejos del objetivo; Google Ads, el que mejor devuelve
        extra += [_fila(m, "google_ads", "VN", 300, 3, 2), _fila(m, "meta", "VN", 300, 2, 0)]
    lineas = _cierre(extra)
    vn = _linea(lineas, "VN: ")
    assert "invertir" in vn and re.search(r"[\d.]+ € más en Google Ads, que en los 3 últimos meses devuelve \d+,\d € "
                                          r"por euro", vn), vn
    assert "Google Ads en VN" not in _linea(lineas, "<b>No funcionó</b>")


def test_cierre_pararlo_solo_con_poco_retorno_y_gasto_relevante():
    sep, octu, nov = MESES_2026[-3:]
    f = _foto(_meses({}, corte=NOV))

    def juicio(gasto_mes, citas, ventas):
        ms = _meses({}, corte=NOV, extra=[_fila(m, "meta", "VO", gasto_mes, citas, v)
                                          for m, v in zip((sep, octu, nov), ventas)])
        return md.juzgar(md.foto_de(ms, _par(), CFG, url=URL), "VO", "meta", (sep, octu, nov))
    assert juicio(200, 1, (0, 0, 0)).estado == "parar"            # 600 € sin ventas: menos de 1 € por euro, relevante
    assert juicio(150, 1, (0, 0, 0)).estado == "sin_juzgar"       # 450 € (no es relevante) y ninguna venta
    assert juicio(400, 2, (0, 1, 0)).estado == "revisar"          # devuelve más de 1 € pero menos de lo de revisar
    assert juicio(1000, 3, (0, 1, 0)).estado == "parar"
    assert f.cfg.telegram["cierre"] == {"ventas_minimas_para_juzgar": 3, "gasto_relevante": 500}
