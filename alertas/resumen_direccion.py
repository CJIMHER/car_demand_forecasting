"""Resumen semanal de Dirección por Telegram: los lunes, en el grupo de Dirección (TELEGRAM_CHAT_DIRECCION).

Lo lanza la tarea de alertas de las 09:15 (infra/jobs/tarea.sh alertas), después del motor: así lleva los avisos del
día. Solo sale los lunes (o con --forzar) y una vez por día. Como mucho `resumen.maximo_lineas` líneas
(config/direccion.yaml):
- los avisos de «Hoy hay que decidir» (como mucho tres), con quién lo lleva;
- por tipo, cuatro cifras: ventas del mes frente al objetivo, previsión de fin de mes, gasto del año frente al
  presupuesto y retorno de los 3 últimos meses.

Los mismos cálculos que el panel (analitica/direccion.py), solo con datos reales. Sin el chat de Dirección, va al del
técnico con «[Para dirección]» delante (alertas/envio.py). Cada envío queda en alertas_salida (que = 'resumen').

Uso:  python -m alertas.resumen_direccion [--forzar] [--sin-telegram] [--hoy AAAA-MM-DD]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Mapping
from datetime import date

import psycopg

from alertas import envio
from analitica import direccion as ad
from ingesta import direccion as idir

LOG = logging.getLogger("alertas.resumen_direccion")
NOMBRES_TIPO = {"VN": "VN", "VO": "VO"}


def componer(pg: psycopg.Connection, hoy: date) -> str | None:
    """El texto del resumen, o None sin datos de Dirección."""
    corte, filas = idir.leer(pg, "real")
    if not filas:
        return None
    cfg = ad.config()
    par = ad.leer_parametros(pg, cfg)
    ms = ad.Meses(corte, filas)
    mes = ad.primero_de_mes(corte)
    prev = {t: ad.prever(ms, par, t, mes, ad.posterior_meta(pg, t), cfg, ad.mejor_canal(ms, par, t)) for t in ad.TIPOS}
    stock = ad.stock_vo_viejo(pg, "real", int(cfg.avisos["stock_vo"]["dias"]))
    avisos = ad.avisos(ms, par, cfg, prev, ad.alertas_motor(pg), stock, NOMBRES_TIPO)[:int(cfg.avisos["maximo"])]
    lunes = hoy.fromordinal(hoy.toordinal() - hoy.weekday())
    lineas = [ad.texto("resumen.cabecera", lunes=f"{lunes:%d-%m}")]
    if avisos:
        lineas += [ad.texto("resumen.aviso", texto=a.texto, responsable=ad.texto(f"responsables.{a.responsable}"))
                   for a in avisos]
    else:
        lineas.append(ad.texto("resumen.sin_avisos"))
    per = ad.periodos(corte)
    for t in ad.TIPOS:
        actual = ad.sumar(ms, par, (mes,), False, t, ("meta", "google_ads", "otros"))
        anio = ad.sumar(ms, par, per["anio"].meses, False, t, ad.CANALES) if per["anio"].meses else None
        tres = ad.sumar(ms, par, per["tres_meses"].meses, False, t, ad.CANALES)
        p = prev[t]
        gasto = ad.gasto_para_presupuesto(anio, cfg.gasto_base) if anio else None
        lineas.append(ad.texto("resumen.tipo", tipo=t, ventas=ad._n(actual.ventas), objetivo=ad._n(p.objetivo),
                               prevision=f"{p.ventas[1]} ({p.ventas[0]}–{p.ventas[2]}, {ad._pct(p.probabilidad)} de llegar)",
                               gasto=ad._euros(gasto), presupuesto=ad._euros(anio.presupuesto if anio else None),
                               roi=ad._pct(tres.roi(con_fijo=True))))
    return "\n".join(lineas[:cfg.maximo_lineas])


def enviar(pg: psycopg.Connection, hoy: date, forzar: bool = False, enviar_fn=None,
           entorno: Mapping[str, str] | None = None, sin_telegram: bool = False) -> str:
    """Qué ha pasado, en una frase."""
    if hoy.weekday() != 0 and not forzar:
        return "hoy no es lunes: sin resumen"
    if pg.execute("SELECT 1 FROM alertas_salida WHERE que = 'resumen' AND fecha = %s AND estado = 'enviado'",
                  (hoy,)).fetchone() and not forzar:
        return "el resumen de hoy ya se envió"
    texto = componer(pg, hoy)
    if texto is None:
        return "sin datos de Dirección: sin resumen"
    entorno = os.environ if entorno is None else entorno
    dest, chat = envio.destino("direccion", entorno)
    if dest != "direccion":
        texto = f"[Para dirección] {texto}"
    if sin_telegram:
        print(texto)
        return "sin enviar (--sin-telegram)"
    estado, intentos, error = envio._intentar(enviar_fn or envio.telegram.enviar, texto, chat)
    envio._registrar(pg, hoy, "resumen", "direccion", dest, texto, estado, intentos=intentos, error=error)
    if error:
        LOG.warning("Resumen de Dirección sin enviar: %s", error)
    return f"{estado}" + (f" ({error})" if error else "")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--forzar", action="store_true", help="aunque no sea lunes o ya se haya enviado")
    parser.add_argument("--sin-telegram", action="store_true", help="solo lo escribe en pantalla")
    parser.add_argument("--hoy", type=date.fromisoformat)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ingesta.db import conectar
    from panel.formato import hoy as hoy_madrid
    with conectar(autocommit=True) as pg:
        print("Resumen de Dirección:", enviar(pg, args.hoy or hoy_madrid(), args.forzar,
                                              sin_telegram=args.sin_telegram))
    return 0


if __name__ == "__main__":
    sys.exit(main())
