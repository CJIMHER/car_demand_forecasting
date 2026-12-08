"""Negociaciones y ventas por semana y vendedor de Walcu (make walcu-vendedores-cargar FICHERO=…).

Para el bloque «Vendedores» de Dirección: cuántas negociaciones necesita cada vendedor para cerrar una venta. Cuando
llegue la API de Walcu, saldrá de ahí.

CSV con exactamente las columnas  semana, mes, vendedor, tipo, negociaciones, vendidas, que genera en el Mac
scripts/walcu_agregar.py --vendedores a partir de la exportación de negociaciones, con las mismas exclusiones que el
resto (Covey, comerciales excluidos, coches de otras marcas):
- semana: el lunes de la semana ISO;
- mes: AAAA-MM, el de la fecha real (apertura para las negociaciones, cierre para las vendidas); una semana que cruza
  dos meses va en dos filas. Un CSV antiguo sin mes se acepta, con un aviso (cada semana, en el mes de su jueves);
- vendedor: tal como viene en Walcu (es personal del concesionario, no un cliente);
- negociaciones: abiertas esa semana (Fecha Negociación); vendidas: cerradas como vendidas esa semana (Fecha de cierre).

Solo recuentos. Se rechaza ENTERO si algo no vale (mismas comprobaciones de datos personales que el CSV de leads: ni
teléfonos ni correos). Cada carga sustituye las SEMANAS que trae (solo añadir; walcu_vendedor_semana_vigente).

Uso:  python -m ingesta.walcu_vendedores cargar|comprobar --nombre vendedores.csv < vendedores.csv
"""

from __future__ import annotations

import sys
from datetime import date

from ingesta import cargas_csv
from ingesta.walcu import lunes

COLUMNAS = ("semana", "mes", "vendedor", "tipo", "negociaciones", "vendidas")
ANTIGUAS = tuple(c for c in COLUMNAS if c != "mes")


def validar(contenido: bytes, hoy: date | None = None) -> list[dict]:
    def fila(crudo, problema):
        semana = lunes(crudo["semana"])
        if isinstance(semana, str):
            problema("semana", semana.replace("del lead", "de la negociación"))
        if not crudo["vendedor"] or len(crudo["vendedor"]) > 120:
            problema("vendedor", "vacío o de más de 120 caracteres")
        return {"semana": semana, "mes": cargas_csv.mes(crudo, semana, problema), "vendedor": crudo["vendedor"],
                "tipo": cargas_csv.tipo(crudo, problema),
                "negociaciones": cargas_csv.entero(crudo, "negociaciones", problema),
                "vendidas": cargas_csv.entero(crudo, "vendidas", problema)}
    return cargas_csv.leer(contenido, COLUMNAS, fila, COLUMNAS[:4], ANTIGUAS)


def cargar_con(pg, contenido: bytes, nombre: str, hoy: date, subir=None) -> dict:
    filas = validar(contenido, hoy)
    semanas = {f["semana"] for f in filas}
    r = cargas_csv.guardar(pg, "walcu_vendedor_semana", COLUMNAS, filas, contenido, nombre, "semana", semanas,
                           "walcu/vendedores", hoy, subir)
    if not r["ya_cargado"]:
        r["resumen"] = (f"{len(semanas)} semanas, del {min(semanas):%d-%m-%Y} al {max(semanas):%d-%m-%Y}, "
                        f"{len({f['vendedor'] for f in filas})} vendedores, "
                        f"{sum(f['negociaciones'] for f in filas)} negociaciones y "
                        f"{sum(f['vendidas'] for f in filas)} vendidas: cada semana sustituye a la que hubiera.")
        from ingesta import direccion
        direccion.actualizar_vendedores(pg)
    if any(f["mes"] is None for f in filas):
        r["avisos"] = [cargas_csv.SIN_MES]
    return r


def main(argv=None, entrada=None) -> int:
    return cargas_csv.orden(argv, entrada, __doc__, "walcu_vendedores", validar, cargar_con)


if __name__ == "__main__":
    sys.exit(main())
