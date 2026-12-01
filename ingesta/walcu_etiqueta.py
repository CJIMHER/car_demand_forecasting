"""Leads de la web por semana, tipo y etiqueta UTM (make walcu-etiqueta-cargar FICHERO=/ruta.csv).

CSV con exactamente las columnas  semana, tipo, etiqueta, leads, citas, ventas, num_inexistente, que genera en el Mac
scripts/walcu_agregar.py. Solo recuentos: ni el UTM de ningún lead ni nada personal; se rechaza entero si algo no
vale, con las mismas comprobaciones que el CSV de leads. Cada carga sustituye las SEMANAS que trae (solo añadir;
walcu_web_etiqueta_semana_vigente). Solo sirve para el reparto por etiqueta, nunca para los totales.

Uso:  python -m ingesta.walcu_etiqueta cargar|comprobar --nombre etiquetas.csv < etiquetas.csv
"""

from __future__ import annotations

import sys
from datetime import date

from ingesta import cargas_csv, gads
from ingesta.walcu import lunes

COLUMNAS = ("semana", "tipo", "etiqueta", *gads.CAMPOS)


def validar(contenido: bytes, hoy: date | None = None) -> list[dict]:
    def fila(crudo, problema):
        semana = lunes(crudo["semana"])
        if isinstance(semana, str):
            problema("semana", semana)
        if crudo["etiqueta"] not in gads.ETIQUETAS:
            problema("etiqueta", "debe ser " + ", ".join(gads.ETIQUETAS))
        return {"semana": semana, "tipo": cargas_csv.tipo(crudo, problema), "etiqueta": crudo["etiqueta"],
                **{c: cargas_csv.entero(crudo, c, problema) for c in gads.CAMPOS}}
    return cargas_csv.leer(contenido, COLUMNAS, fila, ("semana", "tipo", "etiqueta"))


def cargar_con(pg, contenido: bytes, nombre: str, hoy: date, subir=None) -> dict:
    filas = validar(contenido, hoy)
    semanas = {f["semana"] for f in filas}
    r = cargas_csv.guardar(pg, "walcu_web_etiqueta_semana", COLUMNAS, filas, contenido, nombre, "semana", semanas,
                           "walcu/etiqueta", hoy, subir)
    if not r["ya_cargado"]:
        r["resumen"] = (f"{len(semanas)} semanas, del {min(semanas):%d-%m-%Y} al {max(semanas):%d-%m-%Y}: cada una "
                        "sustituye a la que hubiera.")
        from ingesta import referencias_meta as ref
        ref.actualizar(pg)                      # también rehace Google Ads
    return r


def main(argv=None, entrada=None) -> int:
    return cargas_csv.orden(argv, entrada, __doc__, "walcu_etiqueta", validar, cargar_con)


if __name__ == "__main__":
    sys.exit(main())
