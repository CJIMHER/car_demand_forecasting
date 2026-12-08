"""Mensajes de Telegram al grupo de Dirección (TELEGRAM_CHAT_DIRECCION), con la tarea de alertas de las 09:15
(infra/jobs/tarea.sh alertas), después del motor:

1. el día 1, el cierre del mes que acaba de terminar;
2. los lunes, el resumen semanal;
3. cada día, los avisos puntuales: un indicador de «Hoy hay que decidir» que pasa a rojo. Como mucho
   telegram.avisos_puntuales.maximo_al_dia al día (el de más euros en juego primero; los demás, otro día) y no se repite
   mientras siga en rojo: solo vuelve a avisar si sale del rojo y vuelve a entrar. Un aviso que ya iba en el resumen
   semanal cuenta como avisado.

Textos en alertas/mensajes_direccion.py y config/mensajes_telegram_direccion.yaml; qué se envía, en config/direccion.yaml
(telegram). Cada día queda el estado de cada indicador (direccion_indicador_estado) y cada envío, en alertas_salida
('resumen', 'cierre' y 'aviso_direccion', con los indicadores avisados). Sin el chat de Dirección, va al del técnico
con «[Para dirección]» delante (alertas/envio.py).

Uso:  python -m alertas.resumen_direccion [--forzar semanal|cierre] [--sin-telegram] [--hoy AAAA-MM-DD]
      (--sin-telegram: solo los escribe en pantalla, sin enviar ni anotar nada)
"""

from __future__ import annotations

import argparse
import functools
import logging
import os
import sys
from collections.abc import Mapping
from datetime import date

import psycopg
from psycopg.types.json import Jsonb

from alertas import envio
from alertas import mensajes_direccion as md
from analitica import direccion as ad
from ingesta import telegram

LOG = logging.getLogger("alertas.resumen_direccion")
QUE = {"semanal": "resumen", "cierre": "cierre", "aviso": "aviso_direccion"}
FECHA_MINIMA = date(2000, 1, 1)


def enviar_html():
    return functools.partial(telegram.enviar, formato="HTML")


def mandar(pg, hoy: date, que: str, texto: str, entorno: Mapping[str, str], enviar_fn=None,
           indicadores: list[str] = (), sin_telegram: bool = False) -> str:
    """Envía un mensaje al chat de Dirección (o al del técnico, con el destinatario delante) y lo anota."""
    dest, chat = envio.destino("direccion", entorno)
    if dest != "direccion":
        texto = f"{md.t('pie.para_otro')} {texto}"
    if sin_telegram:
        print(f"--- {que} (iría al chat de {dest})\n{texto}\n")
        return "sin enviar (--sin-telegram)"
    estado, intentos, error = envio._intentar(enviar_fn or enviar_html(), texto, chat)
    envio._registrar(pg, hoy, que, "direccion", dest, texto, estado, intentos=intentos, error=error,
                     alertas=[{"indicador": i} for i in indicadores])
    if error:
        LOG.warning("Mensaje de Dirección (%s) sin enviar: %s", que, error)
    return estado + (f" ({error})" if error else "")


def ya_enviado(pg, hoy: date, que: str) -> int:
    return pg.execute("SELECT count(*) FROM alertas_salida WHERE que = %s AND rol = 'direccion' AND fecha = %s "
                      "AND estado = 'enviado'", (que, hoy)).fetchone()[0]


def registrar_estados(pg, hoy: date, f: md.Foto) -> None:
    """El estado de hoy de cada indicador (rojo si tiene aviso). El primero del día se queda."""
    rojos = {a.indicador for a in f.avisos if a.indicador}
    for i in ad.indicadores():
        pg.execute("INSERT INTO direccion_indicador_estado (fecha, indicador, estado) VALUES (%s, %s, %s) "
                   "ON CONFLICT DO NOTHING", (hoy, i, "rojo" if i in rojos else "normal"))


def avisado(pg, hoy: date, indicador: str) -> bool:
    """¿Se ha avisado ya de este indicador desde que entró en rojo? (en un aviso, el resumen semanal o el cierre)"""
    normal = pg.execute("SELECT max(fecha) FROM direccion_indicador_estado WHERE indicador = %s AND estado = 'normal' "
                        "AND fecha < %s", (indicador, hoy)).fetchone()[0]
    return pg.execute("""SELECT 1 FROM alertas_salida WHERE rol = 'direccion' AND estado = 'enviado'
                         AND que IN ('resumen', 'cierre', 'aviso_direccion') AND fecha > %s AND fecha <= %s
                         AND alertas @> %s LIMIT 1""",
                      (normal or FECHA_MINIMA, hoy, Jsonb([{"indicador": indicador}]))).fetchone() is not None


def pendientes(pg, hoy: date, f: md.Foto) -> list[ad.Aviso]:
    """Los avisos en rojo de los que aún no se ha avisado, de más a menos euros en juego."""
    return [a for a in f.avisos if a.indicador and not avisado(pg, hoy, a.indicador)]


def diario(pg: psycopg.Connection, hoy: date, entorno: Mapping[str, str] | None = None, enviar_fn=None,
           forzar: tuple[str, ...] = (), sin_telegram: bool = False) -> dict[str, str]:
    """Lo que toque hoy. Devuelve {mensaje: qué ha pasado}."""
    entorno = os.environ if entorno is None else entorno
    f = md.foto(pg, entorno)
    if f is None:
        return {"dirección": "sin datos de Dirección: sin mensajes"}
    tg, res = f.cfg.telegram, {}
    if not sin_telegram:
        registrar_estados(pg, hoy, f)
    if tg["cierre_mes"] and (hoy.day == 1 or "cierre" in forzar):
        if ya_enviado(pg, hoy, QUE["cierre"]) and "cierre" not in forzar:
            res["cierre"] = "ya se envió hoy"
        else:
            texto = md.cierre(f, hoy)
            res["cierre"] = (mandar(pg, hoy, QUE["cierre"], texto, entorno, enviar_fn, sin_telegram=sin_telegram)
                             if texto else "sin datos del mes")
    if tg["semanal"] and (hoy.weekday() == 0 or "semanal" in forzar):
        if ya_enviado(pg, hoy, QUE["semanal"]) and "semanal" not in forzar:
            res["semanal"] = "ya se envió hoy"
        else:
            indicadores = [a.indicador for a in md.a_decidir(f) if a.indicador]
            res["semanal"] = mandar(pg, hoy, QUE["semanal"], md.situacion(f), entorno, enviar_fn, indicadores,
                                    sin_telegram)
    if tg["avisos_puntuales"]["activo"]:
        libres = int(tg["avisos_puntuales"]["maximo_al_dia"]) - ya_enviado(pg, hoy, QUE["aviso"])
        pend = pendientes(pg, hoy, f)
        if not pend:
            res["aviso"] = "ningún indicador nuevo en rojo"
        elif libres <= 0:
            res["aviso"] = f"{len(pend)} en rojo sin avisar: ya se envió el aviso de hoy"
        else:
            res["aviso"] = "; ".join(
                mandar(pg, hoy, QUE["aviso"], md.puntual(f, a), entorno, enviar_fn, [a.indicador], sin_telegram)
                for a in pend[:libres])
            if len(pend) > libres:
                res["aviso"] += f" (quedan {len(pend) - libres} para otro día)"
    return res


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--forzar", action="append", choices=["semanal", "cierre"], default=[],
                        help="aunque no sea lunes (semanal) o día 1 (cierre), o ya se haya enviado")
    parser.add_argument("--sin-telegram", action="store_true", help="solo los escribe en pantalla")
    parser.add_argument("--hoy", type=date.fromisoformat)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ingesta.db import conectar
    from panel.formato import hoy as hoy_madrid
    with conectar(autocommit=True) as pg:
        for que, resultado in diario(pg, args.hoy or hoy_madrid(), forzar=tuple(args.forzar),
                                     sin_telegram=args.sin_telegram).items():
            print(f"Dirección, {que}: {resultado}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
