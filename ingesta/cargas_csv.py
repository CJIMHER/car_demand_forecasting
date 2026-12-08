"""Piezas comunes de las cargas por CSV con columnas cerradas (facturas de Google Ads y etiquetas de la web): lectura,
datos personales, bucket y sustitución por periodos sin borrar nada.

Un fichero que no vale se rechaza ENTERO; los mensajes dicen fila y columna, nunca el valor.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import re
import sys
import tempfile
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import psycopg

from ingesta import conectores as cx
from ingesta.walcu import ErrorWalcu, personal


def leer(contenido: bytes, columnas: tuple[str, ...], fila: Callable[[dict, Callable[[str, str], None]], dict],
         clave: tuple[str, ...], antiguas: tuple[str, ...] | None = None) -> list[dict]:
    """Filas validadas. `fila(crudo, problema)` convierte una; problema(columna, qué) la rechaza. `antiguas`: otra
    cabecera que se sigue aceptando (la de antes de añadir una columna; la que falta no llega en `crudo`)."""
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErrorWalcu(["el fichero no está en UTF-8"]) from None
    primera = texto.split("\n", 1)[0]
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=";" if primera.count(";") > primera.count(",") else ",")
    cabecera = tuple(c.strip() for c in next(lector, []))
    if antiguas and cabecera == antiguas:
        columnas, clave = antiguas, tuple(c for c in clave if c in antiguas)
    elif cabecera != columnas:
        raise ErrorWalcu(["columnas admitidas, exactamente y en este orden: " + ", ".join(columnas)])
    problemas: list[str] = []
    filas, vistas = [], {}
    for n, valores in enumerate(lector, 2):
        if not any(v.strip() for v in valores):
            continue
        if len(valores) != len(columnas):
            problemas.append(f"fila {n}: tiene {len(valores)} valores y la cabecera {len(columnas)}")
            continue
        crudo = dict(zip(columnas, (v.strip() for v in valores)))
        antes = len(problemas)
        for col, v in crudo.items():
            if personal(v):
                problemas.append(f"fila {n}, columna {col}: parece {personal(v)}")
        f = fila(crudo, lambda col, que, n=n: problemas.append(f"fila {n}, columna {col}: {que}"))
        if len(problemas) > antes:
            continue
        k = tuple(f[c] for c in clave)
        if k in vistas:
            problemas.append(f"fila {n}: repite {', '.join(clave)} de la fila {vistas[k]}")
            continue
        vistas[k] = n
        filas.append(f)
    if problemas:
        raise ErrorWalcu(problemas)
    if not filas:
        raise ErrorWalcu(["el fichero no tiene filas"])
    return filas


def tipo(crudo: dict, problema) -> str:
    if crudo["tipo"] not in ("VN", "VO"):
        problema("tipo", "debe ser VN o VO")
    return crudo["tipo"]


SIN_MES = ("el fichero no trae la columna mes (es de antes del 08-12-2026): las cifras por mes de Dirección serán "
           "aproximadas (cada semana, en el mes de su jueves); vuelve a generarlo con make walcu-agregar")


def mes(crudo: dict, semana, problema) -> date | None:
    """La columna mes (AAAA-MM: el mes de la fecha real) como el día 1 de ese mes; tiene que tocar la semana. Sin la
    columna (CSV antiguo), None."""
    if "mes" not in crudo:
        return None
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", crudo["mes"]):
        problema("mes", "no es AAAA-MM")
        return None
    m = date(int(crudo["mes"][:4]), int(crudo["mes"][5:]), 1)
    if isinstance(semana, date):
        siguiente = date(m.year + m.month // 12, m.month % 12 + 1, 1)
        if not (m <= semana + timedelta(days=6) and semana < siguiente):
            problema("mes", "no toca ningún día de la semana")
    return m


def entero(crudo: dict, col: str, problema) -> int | None:
    if not re.fullmatch(r"[0-9]{1,8}", crudo[col]):
        problema(col, "no es un entero no negativo")
        return None
    return int(crudo[col])


def guardar(pg: psycopg.Connection, tabla: str, columnas: tuple[str, ...], filas: list[dict], contenido: bytes,
            nombre: str, periodo: str, periodos: set, carpeta: str, hoy: date, subir=None) -> dict:
    """Bucket y después filas nuevas (solo añadir). `periodo` es la columna de la vista <tabla>_vigente que se sustituye
    entera (semana, mes). Si este mismo fichero ya es el vigente en todos sus periodos, no se repite; si otro lo
    sustituyó después, sí se vuelve a cargar."""
    nombre = Path(nombre or "carga.csv").name                # solo el nombre: la ruta del Mac no se guarda
    nombre = "carga.csv" if personal(nombre) else nombre
    h = hashlib.sha256(contenido).hexdigest()
    vigentes = {p for (p,) in pg.execute(f"SELECT DISTINCT {periodo} FROM {tabla}_vigente WHERE huella_fichero = %s", (h,))}
    if vigentes == periodos:
        return {"fichero": nombre, "filas": len(filas), "ya_cargado": True}
    momento = cx.ahora()
    run_id = f"{carpeta.replace('/', '-')}-{momento:%Y%m%dT%H%M%S%f}-{h[:8]}"
    with tempfile.TemporaryDirectory(prefix="cdf_csv_") as tmp:
        with gzip.open(Path(tmp) / f"{run_id}.csv.gz", "wb", compresslevel=6) as g:
            g.write(contenido)
        (subir or cx.subir_rclone)(Path(tmp), f"{carpeta}/{hoy.isoformat()}")
    with pg.transaction(), pg.cursor() as cur:
        cur.executemany(f"INSERT INTO {tabla} (fecha_carga, run_id, fichero_origen, huella_fichero, {', '.join(columnas)}) "
                        f"VALUES (%s, %s, %s, %s, {', '.join(['%s'] * len(columnas))})",
                        [(momento, run_id, nombre, h, *(f[c] for c in columnas)) for f in filas])
    return {"fichero": nombre, "filas": len(filas), "run_id": run_id, "ya_cargado": False}


def orden(argv, entrada, doc: str, fuente: str, validar, cargar_con) -> int:
    """Línea de órdenes común: cargar o comprobar, con el fichero por la entrada estándar."""
    from ingesta.scrapers_vw import hoy_madrid
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("orden", choices=("cargar", "comprobar"))
    parser.add_argument("--nombre", default="carga.csv", help="nombre del fichero (se guarda sin la ruta)")
    args = parser.parse_args(argv)
    hoy = hoy_madrid()
    contenido = (entrada or sys.stdin.buffer).read()
    try:
        if args.orden == "comprobar":
            print(f"Fichero correcto: {len(validar(contenido, hoy))} filas.")
            return 0
        from ingesta.db import conectar
        with conectar(autocommit=True) as pg:
            r = cargar_con(pg, contenido, args.nombre, hoy)
            if not r["ya_cargado"]:
                cx.anotar_tipo(pg, fuente, hoy, "carga", "ok", {k: r[k] for k in ("fichero", "filas", "run_id")})
    except ErrorWalcu as exc:
        print(exc, file=sys.stderr)
        return 2
    except cx.ErrorDescarga as exc:
        print(f"No se ha cargado nada: {exc}", file=sys.stderr)
        return 1
    print("Ese fichero ya es el vigente: no se carga otra vez." if r["ya_cargado"] else
          f"Cargadas {r['filas']} filas ({r['run_id']}). {r['resumen']}")
    for a in r.get("avisos", []):
        print(f"Aviso: {a}.")
    return 0
