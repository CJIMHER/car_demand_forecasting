"""Negociaciones de Walcu por semana de apertura y ventas por semana de cierre (make walcu-negociaciones-cargar FICHERO=…).

Para la comparación anual por fechas (ingesta/comparacion_anual.py): negociaciones abiertas y ventas cerradas en el
periodo, como las cuenta Walcu, frente a la cohorte por semana del lead del resto del panel.

CSV con exactamente las columnas  semana, mes, fecha, origen, tipo, modelo, n, que genera en el Mac
scripts/walcu_agregar.py --negociaciones-semana a partir de la exportación de negociaciones:
- semana: el lunes de la semana ISO de la fecha;
- mes: AAAA-MM, el mes de la fecha real (de apertura o de cierre). Una semana que cruza dos meses va en dos filas, una
  por mes: lo mensual de Dirección se cuenta por el mes, nunca por la semana. Un CSV antiguo sin mes se acepta, con
  un aviso: sus semanas cuentan en el mes de su jueves (aproximado);
- fecha: «apertura» (Fecha Negociación: toda negociación que cuenta) o «cierre_vendida» (Fecha de cierre de las
  vendidas). Una venta está en las dos: la semana en que se abrió y la semana en que se cerró;
- origen: el de la negociación agrupado como los de los leads (Facebook, la web propia, Google Ads, Carwow… u «otros»);
- tipo VN o VO; modelo, el del catálogo o tal como viene; n, cuántas.

Solo recuentos. Se rechaza ENTERO si algo no vale (mismas comprobaciones de datos personales que el CSV de leads). Cada
carga sustituye las SEMANAS que trae (solo añadir; walcu_negociaciones_semana_vigente). Las ventas por fecha que usa
la campaña general siguen en walcu_ventas (mismo agregado, otra tabla): aquí no se suman a ellas.

Uso:  python -m ingesta.walcu_negociaciones cargar|comprobar --nombre negociaciones.csv < negociaciones.csv
"""

from __future__ import annotations

import sys
from datetime import date

from ingesta import cargas_csv
from ingesta.walcu import lunes

COLUMNAS = ("semana", "mes", "fecha", "origen", "tipo", "modelo", "n")
ANTIGUAS = tuple(c for c in COLUMNAS if c != "mes")          # sin mes (antes del 08-12-2026): se acepta con aviso
FECHAS = ("apertura", "cierre_vendida")


def validar(contenido: bytes, hoy: date | None = None) -> list[dict]:
    def fila(crudo, problema):
        semana = lunes(crudo["semana"])
        if isinstance(semana, str):
            problema("semana", semana.replace("del lead", "de la negociación"))
        if crudo["fecha"] not in FECHAS:
            problema("fecha", "debe ser " + " o ".join(FECHAS))
        for col in ("origen", "modelo"):
            if not crudo[col] or len(crudo[col]) > 120:
                problema(col, "vacío o de más de 120 caracteres")
        return {"semana": semana, "mes": cargas_csv.mes(crudo, semana, problema), "fecha": crudo["fecha"],
                "origen": crudo["origen"],
                "tipo": cargas_csv.tipo(crudo, problema), "modelo": crudo["modelo"],
                "n": cargas_csv.entero(crudo, "n", problema)}
    return cargas_csv.leer(contenido, COLUMNAS, fila, COLUMNAS[:6], ANTIGUAS)


def cargar_con(pg, contenido: bytes, nombre: str, hoy: date, subir=None) -> dict:
    filas = validar(contenido, hoy)
    semanas = {f["semana"] for f in filas}
    r = cargas_csv.guardar(pg, "walcu_negociaciones_semana", COLUMNAS, filas, contenido, nombre, "semana", semanas,
                           "walcu/negociaciones", hoy, subir)
    if not r["ya_cargado"]:
        n = {f: sum(x["n"] for x in filas if x["fecha"] == f) for f in FECHAS}
        r["resumen"] = (f"{len(semanas)} semanas, del {min(semanas):%d-%m-%Y} al {max(semanas):%d-%m-%Y}, con "
                        f"{n['apertura']} negociaciones abiertas y {n['cierre_vendida']} ventas cerradas: cada semana "
                        "sustituye a la que hubiera.")
        from ingesta import referencias_meta as ref
        ref.actualizar(pg)                      # también rehace Google Ads y la comparación anual
    if any(f["mes"] is None for f in filas):
        r["avisos"] = [cargas_csv.SIN_MES]
    return r


def main(argv=None, entrada=None) -> int:
    return cargas_csv.orden(argv, entrada, __doc__, "walcu_negociaciones", validar, cargar_con)


if __name__ == "__main__":
    sys.exit(main())
