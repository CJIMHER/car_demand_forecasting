"""Facturas del proveedor de Google Ads (make gads-cargar FICHERO=/ruta.csv).

CSV con exactamente las columnas  fecha_factura, tipo, importe, campana  (AAAA-MM-DD, VN o VO, euros sin IVA con punto
decimal). Se rechaza entero si algo no vale. Cada carga sustituye los MESES que trae, enteros (VN y VO): a
gads_factura solo se añade y gads_factura_vigente da la última carga de cada mes. Después rehace las referencias.

Uso:  python -m ingesta.gads_facturas cargar|comprobar --nombre facturas.csv < facturas.csv
"""

from __future__ import annotations

import re
import sys
from datetime import date
from decimal import Decimal

from ingesta import cargas_csv, gads

COLUMNAS = ("fecha_factura", "tipo", "importe", "campana")


def validar(contenido: bytes, hoy: date) -> list[dict]:
    def fila(crudo, problema):
        fecha = importe = None
        try:
            if not re.fullmatch(r"20\d\d-\d\d-\d\d", crudo["fecha_factura"]):
                raise ValueError
            fecha = date.fromisoformat(crudo["fecha_factura"])
            if fecha > hoy:
                problema("fecha_factura", "es posterior a hoy")
        except ValueError:
            problema("fecha_factura", "no es una fecha válida (AAAA-MM-DD)")
        if re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,2})?", crudo["importe"]):
            importe = Decimal(crudo["importe"])
        else:
            problema("importe", "no es un importe ≥ 0 (euros, con punto decimal)")
        if not crudo["campana"]:
            problema("campana", "vacía")
        return {"fecha_factura": fecha, "tipo": cargas_csv.tipo(crudo, problema), "importe": importe,
                "campana": crudo["campana"]}
    return cargas_csv.leer(contenido, COLUMNAS, fila, COLUMNAS)


def cargar_con(pg, contenido: bytes, nombre: str, hoy: date, subir=None) -> dict:
    filas = validar(contenido, hoy)
    meses = {f["fecha_factura"].replace(day=1) for f in filas}
    traidos = {(f["fecha_factura"].replace(day=1), f["tipo"]) for f in filas}
    habia = set(pg.execute("SELECT DISTINCT mes, tipo FROM gads_factura_vigente WHERE mes = ANY(%s)",
                           (list(meses),)).fetchall())
    r = cargas_csv.guardar(pg, "gads_factura", COLUMNAS, filas, contenido, nombre, "mes", meses, "gads/facturas", hoy,
                           subir)
    if not r["ya_cargado"]:
        r["avisos"] = [f"{m:%m-%Y}: había facturas de {t} y el fichero no las trae; el mes queda sin ellas"
                       for m, t in sorted(habia - traidos)]
        totales = {t: sum((f["importe"] for f in filas if f["tipo"] == t), Decimal(0)) for t in gads.TIPOS}
        r["resumen"] = (", ".join(f"{t} {x} €" for t, x in totales.items())
                        + f". Sustituye los {len(meses)} meses que trae.")
        from ingesta import referencias_meta as ref
        ref.actualizar(pg)          # Google Ads, la comparación anual y Dirección (las facturas son su gasto)
    return r


def main(argv=None, entrada=None) -> int:
    return cargas_csv.orden(argv, entrada, __doc__, "gads_facturas", validar, cargar_con)


if __name__ == "__main__":
    sys.exit(main())
