"""Agrega la exportación de leads de Walcu por semana, origen, campaña y tipo (en el Mac).

Uso:
  .venv/bin/python scripts/walcu_agregar.py ENTRADA.xlsx|ENTRADA.csv SALIDA.csv [--excluidos FICHERO]
  make walcu-agregar ENTRADA=… SALIDA=… [NEGOCIACIONES=… [VENTAS=…] [NEGOCIACIONES_SEMANA=…] [VENDEDORES=…]] [EXCLUIDOS=…]
      Con NEGOCIACIONES (--negociaciones), un lead tiene negociación si lo dice su «Id negociación creada» o si hay una
      negociación con su identificador en «ID Origen Lead». Con VENTAS (--ventas), escribe también el CSV de ventas, y
      con NEGOCIACIONES_SEMANA (--negociaciones-semana), el de negociaciones por semana de apertura y de cierre
      (semana, mes, fecha, origen, tipo, modelo, n; «Fecha Negociación» y «Origen Negociación»; mes, el de la fecha
      real: una semana que cruza dos meses va en dos filas), para
      make walcu-negociaciones-cargar. Con VENDEDORES (--vendedores), el de negociaciones abiertas y vendidas por
      semana, mes, vendedor y tipo (semana, mes, vendedor, tipo, negociaciones, vendidas; «Vendedor»), para
      make walcu-vendedores-cargar: es el único CSV que lleva el nombre del vendedor (personal del concesionario).
      Escribe además <SALIDA>_web_etiqueta.csv: leads de la web por semana, tipo y etiqueta UTM (etiquetas_web de
      config/walcu_export.yaml), para  make walcu-etiqueta-cargar. Sin las columnas UTM en la exportación, no.
  .venv/bin/python scripts/walcu_agregar.py --negociaciones NEGOCIACIONES.xlsx --ventas VENTAS.csv [--excluidos …]
  make walcu-ventas-agregar NEGOCIACIONES=… SALIDA=… [EXCLUIDOS=…]

Con --negociaciones y --ventas, sin ENTRADA, solo lee la exportación de NEGOCIACIONES y escribe las ventas por semana de la VENTA (columnas
semana, tipo, modelo, ventas; lo carga  make walcu-ventas-cargar): venta = Estado «Cerrada / Vendido», fecha =
«Fecha de cierre», tipo de «Tipo negociación» (Nuevo → VN; VO y Km0 → VO), modelo del campo «Modelo» sin la marca
y con el nombre del catálogo (config/concesionario.yaml, modelos), con las mismas exclusiones (sedes y equipos de
empresas del grupo, coches de otras marcas, comerciales excluidos; las de cualquier otra sede cuentan). Columnas y valores en config/walcu_export.yaml
(negociaciones). Antes de escribir, el CSV pasa la validación del servidor (ingesta/walcu_ventas.py).

Lee la exportación tal como la saca el CRM y escribe el CSV que carga  make walcu-cargar  en el servidor,
con exactamente estas columnas:
  semana, origen, campana, tipo, leads, leads_cercana, leads_fuera, leads_sin_zona, citas, ventas, num_inexistente

semana: el lunes (AAAA-MM-DD) de la semana ISO de la fecha del lead. Las citas y las ventas del lead cuentan
en la semana del lead (cohorte), aunque lleguen después.

Solo se leen las columnas de config/walcu_export.yaml (Origen, Detalle campaña, Tipo de vehículo solicitado,
Fecha Lead, Id negociación creada, Resultado última actividad, Estado, Motivo fracaso; solo para la zona,
Código postal; solo para el tipo y las exclusiones, Sede y Equipo; Vendedor, solo si hay comerciales
excluidos o consultas generales; Llamante, solo si hay consultas generales); las demás (nombre, teléfono, correo…) no se leen. Sede, equipo, código postal, vendedor y llamante no se
escriben nunca. En un .xlsx, las celdas de las otras columnas se saltan sin convertirlas.
Los encabezados se buscan en las 10 primeras filas (la primera que trae todas las columnas obligatorias, sin tildes,
mayúsculas ni espacios de más): las anteriores, como el nombre de la tabla en una fila combinada que pone Numbers, se
ignoran. Una columna puede tener varios nombres (alias) en la configuración, p. ej. «Estado de la negociación» o
«Estado» en negociaciones. Si faltan columnas, el error dice de qué exportación (leads o negociaciones) y en qué filas
se buscaron.

- Comerciales excluidos: fichero local opcional (por defecto ~/cdf_walcu/comerciales_excluidos.txt), un
  nombre por línea. Sus leads se descartan antes de agregar. Lleva nombres: no se versiona ni se copia al
  repositorio ni al servidor, y el registro solo dice cuántos leads se han excluido. Si el fichero por
  defecto no existe, no se excluye nada; si se pasa uno con --excluidos y no existe, no se escribe nada.
- Cita: el lead tiene negociación creada (una o varias: una sola cita). Con cita_excluye_presupuesto_telefono: true
  (config/concesionario.yaml), salvo que su «Resultado última actividad» sea una de actividades_no_cita. Venta: lead
  con cita cuyo Estado contiene uno de estados_venta («… (Cerrada / Vendido)») o con una negociación cerrada como
  vendida. Los identificadores con que se enlazan solo están en memoria: no se escriben ni se muestran.
- Tipo (VN o VO), por este orden: 1. el nombre de la campaña ([VN]/[VO], VN o VO al principio, o una de
  palabras_vo: «ocasión», «boutique», «seminuevo» → VO); 2. si no lo dice, sede o equipo de VO (sedes_vo,
  equipos_vo) → VO; 3. el campo «Tipo de vehículo solicitado» (tipos); 4. tipo_por_defecto (VN). Walcu marca
  «Nuevo» casi todos los leads de campañas de ocasión: el campo no sirve como fuente principal.
- Empresas del grupo con su propio marketing (propio.empresas_excluidas de config/concesionario.yaml): los
  leads cuya sede, equipo u origen contienen uno de esos textos se descartan; se cuentan y se avisa.
- Otras marcas: los leads de campañas de otras marcas del grupo (propio.prefijos_excluidos y
  propio.palabras_excluidas de config/concesionario.yaml) se descartan; se cuentan y se avisa.
- Consultas generales (propio.consultas_generales): se descarta el lead con la misma persona de la lista en «Llamante» y
  en «Vendedor», sin el sufijo «(ID n)» que Walcu pone detrás del llamante (sufijo_persona de
  config/walcu_export.yaml). «Llamante» solo se lee si hay lista y nunca se escribe; si la exportación no la trae, error.
- Sedes excluidas (propio.sedes_excluidas): se descartan los leads cuya sede u origen contiene uno de esos textos. Las
  negociaciones de esas sedes y de empresas_excluidas no dan cita ni venta: un lead que solo tiene de esas no es cita, y
  si tiene alguna, la venta no se toma de su Estado sino de sus otras negociaciones.
- Zona: por los dos primeros dígitos del código postal, con la zona cercana de config/concesionario.yaml
  (la provincia propia y provincias_cercanas): cercana, fuera o sin zona (sin código postal válido).
- Número inexistente: el motivo de fracaso contiene alguno de motivos_num_inexistente.
- Origen: los de config/walcu_export.yaml y la web propia (propio.web de config/concesionario.yaml); los
  demás, «otros».

Nunca escribe datos personales, ni en el CSV ni en lo que muestra: solo recuentos y, para ajustar la
configuración, los valores de Estado y Tipo y los motivos de fracaso que se repiten al menos 5 veces (los
que parezcan un correo, un teléfono o un DNI no se muestran nunca). Una campaña cuyo nombre parezca un dato
personal se escribe como «(campaña omitida)». Antes de escribir, el CSV pasa la misma validación que en el
servidor (ingesta/walcu.py): si no la pasa, no se escribe nada.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import io
import re
import secrets
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import yaml  # noqa: E402

from ingesta import concesionario as cc  # noqa: E402
from ingesta import referencias_meta as ref  # noqa: E402
from ingesta import walcu  # noqa: E402
from ingesta import walcu_etiqueta  # noqa: E402
from ingesta.campanas import ETIQUETA, plegar  # noqa: E402

PRIMERA_VN_VO = re.compile(r"(vn|vo)(?![a-z0-9])")      # VN o VO al principio del nombre
SIN_CAMPANA = "(sin campaña)"
OMITIDA = "(campaña omitida)"
# Solo un número de 9 o más dígitos (también como lo guarda Excel: «…0.0» o «1.2E+17»): identificador de campaña de Meta
# que llega por la UTM. Se sustituye antes del control de datos personales, que no cambia.
ID_META = "(id de campaña de Meta)"
SOLO_ID = re.compile(r"[0-9]{9,}(\.0+)?|[0-9](\.[0-9]+)?[eE]\+?([89]|[1-9][0-9])")
OTROS = "otros"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MIN_MOSTRAR = 5
EXCLUIDOS = Path.home() / "cdf_walcu" / "comerciales_excluidos.txt"


class ErrorExportacion(Exception):
    pass


def cargar_config(fichero: Path | None = None) -> dict:
    return yaml.safe_load((fichero or RAIZ / "config" / "walcu_export.yaml").read_text(encoding="utf-8")) or {}


# --------------------------------------------------------------------------- lectura (solo las columnas necesarias)

FILAS_CABECERA = 10        # la fila de encabezados se busca entre las primeras (delante puede ir el título de la tabla)


def nombre_columna(nombre: str | list[str]) -> str:
    """El nombre con el que se muestra una columna de la configuración (el primero de sus alias)."""
    return nombre[0] if isinstance(nombre, list) else nombre


def _buscar(cabecera: list[str], columnas: dict[str, str | list[str]], opcionales: frozenset[str] = frozenset()
            ) -> tuple[dict[str, int], list[str]]:
    """Posición de cada columna pedida (por cualquiera de sus nombres, sin tildes, mayúsculas ni espacios de más) y
    las obligatorias que faltan; las de `opcionales` pueden faltar (no se leen)."""
    plegada = [plegar(c) for c in cabecera]
    indices, faltan = {}, []
    for clave, nombre in columnas.items():
        nombres = nombre if isinstance(nombre, list) else [nombre]
        hay = next((plegar(n) for n in nombres if plegar(n) in plegada), None)
        if hay is not None:
            indices[clave] = plegada.index(hay)
        elif clave not in opcionales:
            falta = " o ".join(f"«{n}»" for n in nombres) if len(nombres) > 1 else nombres[0]
            if clave == "id":                # para ajustar la configuración: columnas (solo el nombre) que podrían ser
                otras = [c for c in cabecera if re.search(r"\b(id|identificador)\b", plegar(c)) and not walcu.personal(c)]
                falta += f" (columnas con «id» en la exportación: {', '.join(otras) or 'ninguna'})"
            faltan.append(falta)
    return indices, faltan


def _de(que: str | None) -> str:
    return f" de {que}" if que else ""


class _Cabecera:
    """Busca la fila de encabezados: la primera, entre las FILAS_CABECERA primeras, que trae todas las columnas
    obligatorias. Las anteriores (título de la tabla, aunque sea una celda combinada) se ignoran."""

    def __init__(self, columnas, opcionales, que):
        self.columnas, self.opcionales, self.que = columnas, opcionales, que
        self.mejor: tuple[int, int, list[str]] | None = None       # (cuántas faltan, fila, cuáles)
        self.ultima = 0

    def probar(self, numero: int, valores: list[str]) -> dict[str, int] | None:
        self.ultima = numero
        indices, faltan = _buscar(valores, self.columnas, self.opcionales)
        if not faltan:
            return indices
        if self.mejor is None or len(faltan) < self.mejor[0]:
            self.mejor = (len(faltan), numero, faltan)
        return None

    def error(self) -> ErrorExportacion:
        if self.mejor is None:
            return ErrorExportacion(f"la exportación{_de(self.que)} está vacía")
        _, fila, faltan = self.mejor
        donde = ("en la fila 1" if self.ultima <= 1 else
                 f"en las filas 1 a {self.ultima}; la que más se parece es la {fila}")
        return ErrorExportacion(f"faltan columnas en la exportación{_de(self.que)} (encabezados buscados {donde}): "
                                + ", ".join(faltan))


def leer_csv(ruta: Path, columnas: dict[str, str], opcionales: frozenset[str] = frozenset(), que: str | None = None):
    bruto = ruta.read_bytes()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("cp1252")
    primeras = "\n".join(texto.split("\n", FILAS_CABECERA)[:FILAS_CABECERA])
    sep = ";" if primeras.count(";") > primeras.count(",") else ("\t" if "\t" in primeras else ",")
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=sep)
    cab, indices = _Cabecera(columnas, opcionales, que), None
    for numero, valores in enumerate(lector, 1):
        if indices is None:
            if numero > FILAS_CABECERA:
                break
            indices = cab.probar(numero, valores)
            continue
        yield {k: (valores[i] if i < len(valores) else "") for k, i in indices.items()}
    if indices is None:
        raise cab.error()


def _columna(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def leer_xlsx(ruta: Path, columnas: dict[str, str], opcionales: frozenset[str] = frozenset(), que: str | None = None):
    """Primera hoja de un .xlsx con la biblioteca estándar: solo las celdas de las columnas pedidas. Los encabezados,
    en la primera de las FILAS_CABECERA primeras filas que trae todas las obligatorias (como sale de Numbers, con el
    nombre de la tabla en una fila combinada delante)."""
    with zipfile.ZipFile(ruta) as z:
        libro = ET.fromstring(z.read("xl/workbook.xml"))
        hoja = libro.find(f"{NS}sheets/{NS}sheet")
        rid = hoja.get(f"{NS_REL}id")
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        destino = next(r.get("Target") for r in rels if r.get("Id") == rid)
        destino = destino.lstrip("/")
        destino = destino if destino.startswith("xl/") else f"xl/{destino}"
        compartidas = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{NS}si"):
                compartidas.append("".join(t.text or "" for t in si.iter(f"{NS}t")))
        indices, buscadas = None, None
        cab, numero = _Cabecera(columnas, opcionales, que), 0
        with z.open(destino) as f:
            for _, fila in ET.iterparse(f):
                if fila.tag != f"{NS}row":
                    continue
                numero = int(fila.get("r") or numero + 1)
                if indices is None and numero > FILAS_CABECERA:
                    break
                valores = {}
                for c in fila.iter(f"{NS}c"):
                    col = _columna(c.get("r", "A"))
                    if buscadas is not None and col not in buscadas:
                        continue                           # columna que no hace falta: no se convierte
                    t = c.get("t")
                    if t == "inlineStr":
                        v = "".join(x.text or "" for x in c.iter(f"{NS}t"))
                    else:
                        el = c.find(f"{NS}v")
                        v = "" if el is None or el.text is None else el.text
                        if t == "s" and v:
                            v = compartidas[int(v)]
                    valores[col] = v
                fila.clear()
                if indices is None:
                    ancho = max(valores) + 1 if valores else 0
                    indices = cab.probar(numero, [valores.get(i, "") for i in range(ancho)])
                    if indices is not None:
                        buscadas = set(indices.values())
                    continue
                yield {k: valores.get(i, "") for k, i in indices.items()}
    if indices is None:
        raise cab.error()


def leer_excluidos(ruta: Path | None) -> frozenset[str]:
    """Nombres de comerciales excluidos (plegados), uno por línea; vacías y # se ignoran. Sin fichero por
    defecto, ninguno. Los nombres no salen nunca de aquí: solo sirven para comparar."""
    if ruta is None:
        if not EXCLUIDOS.is_file():
            return frozenset()
        ruta = EXCLUIDOS
    if not ruta.is_file():
        raise ErrorExportacion("no existe el fichero de comerciales excluidos que se ha indicado")
    return frozenset(plegar(n) for n in ruta.read_text(encoding="utf-8-sig").splitlines()
                     if plegar(n) and not n.lstrip().startswith("#"))


def leer(ruta: Path, columnas: dict[str, str], opcionales: frozenset[str] = frozenset(), que: str | None = None):
    """`que`: qué exportación es («leads», «negociaciones»), para los errores."""
    if ruta.suffix.lower() in (".xlsx", ".xlsm"):
        return leer_xlsx(ruta, columnas, opcionales, que)
    if ruta.suffix.lower() in (".csv", ".txt"):
        return leer_csv(ruta, columnas, opcionales, que)
    raise ErrorExportacion(f"la exportación{_de(que)} tiene que ser .xlsx o .csv")


# --------------------------------------------------------------------------- agregación

def fecha(valor: str) -> date | None:
    v = str(valor or "").strip()
    if not v:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", v):                    # número de serie de Excel
        n = float(v)
        return (datetime(1899, 12, 30) + timedelta(days=n)).date() if 20000 < n < 80000 else None
    for formato in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y %H:%M", "%d-%m-%Y", "%d/%m/%y %H:%M", "%d/%m/%y"):
        try:
            return datetime.strptime(v[:19] if "T" in v else v, formato).date()
        except ValueError:
            continue
    return None


def zona(cp: str, cercanas: tuple[str, ...]) -> str:
    v = re.sub(r"\.0$", "", str(cp or "").strip())
    if not re.fullmatch(r"\d{4,5}", v):
        return "sin_zona"
    v = v.zfill(5)
    if not ("01" <= v[:2] <= "52"):
        return "sin_zona"
    return "cercana" if v[:2] in cercanas else "fuera"


def identificador(valor) -> str:
    """Identificador para enlazar (sin el «.0» de Excel). En notación científica ha perdido cifras: no vale."""
    v = re.sub(r"\.0+$", "", str(valor or "").strip()).casefold()
    if re.fullmatch(r"\d+([.,]\d+)?e\+\d+", v):
        raise ErrorExportacion("los identificadores vienen en notación científica: exporta esa columna como texto")
    return v


class Enlace:
    """Negociaciones por identificador del lead, de la exportación de negociaciones. Solo en memoria."""

    def __init__(self, cfg: dict, conc: cc.Concesionario):
        self.neg = Negociaciones(cfg, conc)
        self.leads: dict[str, tuple[bool, bool]] = {}        # lead → (alguna vendida, alguna en otra sede que las excluidas)
        self.con_excluida: set[str] = set()                   # leads con alguna negociación que no cuenta
        self.sin_columnas: list[str] = []
        self.cuentas: Counter = Counter()

    def anadir(self, fila: dict) -> None:
        self.cuentas["leidas"] += 1
        lead = identificador(fila["lead"])
        if not lead:
            self.cuentas["sin_lead"] += 1
            return
        motivo = "sede_excluida" if self.neg.sede_excluida(fila) else "otra_marca" if self.neg.de_otra_marca(fila) else None
        if motivo:                                   # empresa del grupo o coche de otra marca: no da cita ni venta
            self.cuentas[motivo] += 1
            self.con_excluida.add(lead)
            return
        if lead in self.leads:
            self.cuentas["repetidas"] += 1
        vendida, en_propia = self.leads.get(lead, (False, False))
        propia = not any(self.neg.conc.sede_excluida(fila.get(c)) for c in ("sede", "equipo"))
        self.cuentas["en_sede_excluida"] += not propia
        self.leads[lead] = (vendida or self.neg.vendida(fila), en_propia or propia)


def mapa_origenes(cfg: dict, conc: cc.Concesionario) -> dict[str, str]:
    """Origen plegado → nombre con que se escribe (config/walcu_export.yaml, origenes, y la web propia); los demás van
    a «otros». El mismo para leads y negociaciones."""
    origenes = {plegar(a): nombre for nombre, alias in (cfg.get("origenes") or {}).items()
                for a in [nombre, *(alias or [])]}
    if conc.web:
        origenes[plegar(conc.web)] = conc.web
    return origenes


def origen_escrito(valor, origenes: dict[str, str], conc: cc.Concesionario) -> str:
    """Nombre con que se escribe el origen: el de config/walcu_export.yaml (origenes) o la web propia; una web del grupo
    (google_ads.origenes y patrones), tal cual, en minúsculas, para que el servidor la atribuya a Google Ads; si no,
    «otros»."""
    p = plegar(valor)
    if p in origenes:
        return origenes[p]
    return p if conc.es_google_ads(p) else OTROS


class Agregador:
    def __init__(self, cfg: dict, conc: cc.Concesionario, excluidos: frozenset[str] = frozenset(),
                 enlace: Enlace | None = None):
        self.enlace = enlace
        self.ids_vistos: set[str] = set()
        self.cruce = ref.cargar()                     # canal: Meta (origenes_meta), Google Ads u otros
        self.recuperacion = {plegar(x) for x in (cfg.get("recuperacion") or {}).get("origenes") or [] if plegar(x)}
        self._sal = secrets.token_bytes(32)           # por ejecución: la clave del cliente no sirve fuera de ella
        self.con_cliente = False                      # la exportación trae el identificador del cliente
        self.origen_por_lead: dict[str, str] = {}     # identificador del lead → origen (el original si se recuperó)
        self.canales: Counter = Counter()
        self.conc = conc
        self.cercanas = conc.zona_cercana
        self.excluidos = excluidos
        self.por_telefono = {plegar(x) for x in cfg.get("actividades_no_cita") or []}
        # «Nombre Apellido (ID 104)» en Llamante: el sufijo se quita antes de compararlo con el vendedor
        self.sufijo_persona = re.compile(cfg["sufijo_persona"], re.IGNORECASE) if cfg.get("sufijo_persona") else None
        self.ventas = {plegar(x) for x in cfg.get("estados_venta") or [] if plegar(x)}     # «contiene»
        self.inexistente = [plegar(x) for x in cfg.get("motivos_num_inexistente") or [] if plegar(x)]
        self.tipos = {plegar(a): t for t, alias in (cfg.get("tipos") or {}).items() for a in alias or []}
        self.tipo_defecto = str(cfg.get("tipo_por_defecto") or "VN")
        palabras = [re.escape(plegar(p)) for p in cfg.get("palabras_vo") or [] if plegar(p)]
        self.palabras_vo = re.compile(r"(?<![a-z0-9])(" + "|".join(palabras) + r")(?![a-z0-9])") if palabras \
            else None
        self.sedes_vo = {plegar(s) for s in cfg.get("sedes_vo") or [] if plegar(s)}
        self.equipos_vo = {plegar(e) for e in cfg.get("equipos_vo") or [] if plegar(e)}
        self.origenes = mapa_origenes(cfg, conc)
        self.reglas_etiqueta = [(r["etiqueta"], *({plegar(x) for x in r.get(k) or []}
                                                  for k in ("fuente", "medio", "medio_contiene")))
                                for r in cfg.get("etiquetas_web") or []]
        self.etiquetas: dict[tuple, Counter] = defaultdict(Counter)
        self.con_utm = False                 # la exportación trae las columnas UTM
        self.filas: dict[tuple, Counter] = defaultdict(Counter)
        self.cuentas = Counter()
        self.estados, self.tipos_vistos, self.motivos = Counter(), Counter(), Counter()
        self.tipo_por = Counter()            # de dónde sale el tipo: campana, sede_equipo, campo, defecto

    def sin_sufijo(self, nombre: str | None) -> str | None:
        return self.sufijo_persona.sub("", nombre) if nombre and self.sufijo_persona else nombre

    def tipo_campana(self, campana: str) -> str | None:
        """VN o VO por el nombre de la campaña (las reglas de ámbito de config/campanas.yaml): la etiqueta [VN] o
        [VO]; si no, VN o VO al principio; si no, una palabra de palabras_vo («ocasión», «boutique»,
        «seminuevo») → VO. None si el nombre no lo dice (o lleva las dos etiquetas)."""
        t = plegar(campana)
        etiquetas = set(ETIQUETA.findall(t))
        if etiquetas:
            return etiquetas.pop().upper() if len(etiquetas) == 1 else None
        m = PRIMERA_VN_VO.match(t)
        if m:
            return m.group(1).upper()
        if self.palabras_vo and self.palabras_vo.search(t):
            return "VO"
        return None

    def tipo(self, lead: dict, campana: str) -> str:
        """1. el nombre de la campaña; 2. sede o equipo de VO (sedes_vo, equipos_vo); 3. el campo «Tipo de
        vehículo solicitado» (tipos); 4. tipo_por_defecto."""
        tipo = self.tipo_campana(campana)
        if tipo:
            self.tipo_por["campana"] += 1
            return tipo
        if plegar(lead.get("sede")) in self.sedes_vo or plegar(lead.get("equipo")) in self.equipos_vo:
            self.tipo_por["sede_equipo"] += 1
            return "VO"
        tipo = self.tipos.get(plegar(lead["tipo"]))
        if tipo:
            self.tipo_por["campo"] += 1
            return tipo
        self.tipo_por["defecto"] += 1
        self.cuentas["tipo_por_defecto"] += 1
        return self.tipo_defecto

    def etiqueta(self, lead: dict) -> str:
        """google_ads, meta, sin_etiqueta u otros, por UTM Source y UTM Medium (etiquetas_web)."""
        fuente, medio, campana = (plegar(lead.get(f"utm_{c}")) for c in ("source", "medium", "campaign"))
        if not (fuente or medio or campana):
            return "sin_etiqueta"
        for nombre, fuentes, _, _ in self.reglas_etiqueta:       # la fuente manda sobre el medio
            if fuente in fuentes:
                return nombre
        return self._por_medio(medio)

    def _por_medio(self, medio: str) -> str:
        for nombre, _, medios, partes in self.reglas_etiqueta:
            if medio in medios or any(p in medio for p in partes):
                return nombre
        return "otros"

    def cita_y_venta(self, lead: dict) -> tuple[bool, bool]:
        """Cita: el lead tiene negociación (una o varias), por su campo o por la exportación de negociaciones; con
        cita_excluye_telefono, salvo por su última actividad. Venta: cita con la negociación cerrada como vendida."""
        campo = bool(str(lead["negociacion"] or "").strip())
        i = identificador(lead.get("id")) if self.enlace else ""
        enlazada = self.enlace.leads.get(i) if self.enlace else None
        con_excluida = bool(self.enlace) and i in self.enlace.con_excluida
        if con_excluida and not enlazada:            # solo tiene negociaciones de sedes excluidas
            self.cuentas["solo_sede_excluida"] += 1
            self.cuentas["solo_sede_excluida_campo"] += campo
            return False, False
        if not (campo or enlazada):
            self.cuentas["telefono_sin_negociacion"] += plegar(lead["resultado_actividad"]) in self.por_telefono
            return False, False
        if plegar(lead["resultado_actividad"]) in self.por_telefono:
            self.cuentas["telefono_con_negociacion"] += 1
            if self.conc.cita_excluye_telefono:
                return False, False
        if enlazada:
            self.cuentas["cita_por_los_dos" if campo else "cita_por_negociaciones"] += 1
        else:
            self.cuentas["cita_por_campo"] += 1
        # Con alguna negociación que no cuenta (empresa del grupo, otra marca), el Estado del lead puede ser el de esa: mandan las demás
        por_estado = not con_excluida and any(v in plegar(lead["estado"]) for v in self.ventas)
        return True, por_estado or bool(enlazada and enlazada[0])

    def anadir(self, lead: dict) -> None:
        if self.enlace and (i := identificador(lead.get("id"))):
            self.cuentas["ids_repetidos"] += i in self.ids_vistos
            self.ids_vistos.add(i)
        self.con_utm = self.con_utm or {"utm_source", "utm_medium", "utm_campaign"} <= set(lead)
        self.cuentas["leidos"] += 1
        if self.excluidos and plegar(lead.get("comercial")) in self.excluidos:
            self.cuentas["excluidos"] += 1
            return
        if self.conc.consulta_general(self.sin_sufijo(lead.get("llamante")), self.sin_sufijo(lead.get("comercial"))):
            self.cuentas["consultas_generales"] += 1
            return
        if any(self.conc.otra_empresa(lead.get(c)) for c in ("sede", "equipo", "origen")):
            self.cuentas["otra_empresa"] += 1
            return
        if self.conc.sede_excluida(lead.get("sede")):          # nunca por la web de origen
            i = identificador(lead.get("id")) if self.enlace else ""
            if not (self.enlace and self.enlace.leads.get(i, (False, False))[1]):
                self.cuentas["sede_excluida"] += 1
                return
            self.cuentas["sede_excluida_con_negociacion"] += 1
        if self.conc.otra_marca(lead["campana"]):
            self.cuentas["otra_marca"] += 1
            return
        d = fecha(lead["fecha"])
        if d is None:
            self.cuentas["sin_fecha"] += 1
            return
        origen = origen_escrito(lead["origen"], self.origenes, self.conc)
        canal = self.cruce.canal(origen, self.conc)
        self.canales[canal] += 1
        if canal == "google_ads" and origen not in (self.conc.web, "Google Ads"):
            self.canales["otras_webs"] += 1
        if lead.get("_recuperacion"):
            self.cuentas[f"recuperacion_{lead['_recuperacion']}"] += 1
            if lead["_recuperacion"] == "enlazada":
                self.cuentas[f"recuperacion_a_{canal}"] += 1
        campana = re.sub(r"\s+", " ", str(lead["campana"] or "")).strip() or SIN_CAMPANA
        if SOLO_ID.fullmatch(campana):
            campana = ID_META
            self.cuentas["ids_de_campana"] += 1
        elif walcu.personal(campana):
            campana = OMITIDA
            self.cuentas["campanas_omitidas"] += 1
        tipo_crudo = plegar(lead["tipo"])
        tipo = self.tipo(lead, campana)
        estado = plegar(lead["estado"])
        motivo = plegar(lead["motivo_fracaso"])
        cita, venta = self.cita_y_venta(lead)
        a = self.filas[((d - timedelta(days=d.weekday())).isoformat(), origen, campana, tipo)]
        a["leads"] += 1
        a[f"leads_{zona(lead['codigo_postal'], self.cercanas)}"] += 1
        a["citas"] += cita
        a["ventas"] += venta
        a["num_inexistente"] += any(m in motivo for m in self.inexistente)
        if self.conc.web and origen == self.conc.web:
            e = self.etiquetas[((d - timedelta(days=d.weekday())).isoformat(), tipo, self.etiqueta(lead))]
            e["leads"] += 1
            # Con la regla anterior (en orden, fuente o medio) eran google_ads: cuántos cambian, por tipo
            medio = plegar(lead.get("utm_medium"))
            if self.etiqueta(lead) == "meta" and medio and self._por_medio(medio) == "google_ads":
                self.cuentas[f"meta_con_medio_de_google_{tipo}"] += 1
            e["citas"] += cita
            e["ventas"] += venta
            e["num_inexistente"] += any(m in motivo for m in self.inexistente)
        self.estados[estado or "(vacío)"] += 1
        self.tipos_vistos[tipo_crudo or "(vacío)"] += 1
        if motivo:
            self.motivos[motivo] += 1

    def clave_cliente(self, valor) -> str | None:
        """Clave seudonimizada del cliente (HMAC-SHA256 con la sal de esta ejecución). Solo en memoria: nunca se escribe."""
        v = re.sub(r"\.0+$", "", str(valor or "").strip()).casefold()
        return hmac.new(self._sal, v.encode("utf-8"), hashlib.sha256).hexdigest() if v else None

    def recuperar(self, leads: list[dict]) -> None:
        """Un lead de Recuperación (recuperacion.origenes) cuenta por el canal por el que entró el cliente la primera vez:
        toma origen y campaña del primer lead anterior del mismo cliente que no es de Recuperación. Sin lead anterior, se
        queda en Recuperación. Quita la clave del cliente de cada lead al terminar."""
        previos: dict[str, list] = defaultdict(list)
        for lead in leads:
            d = fecha(lead["fecha"])
            if lead.get("_cliente") and d and plegar(lead["origen"]) not in self.recuperacion:
                previos[lead["_cliente"]].append((d, lead["origen"], lead["campana"]))
        for lista in previos.values():
            lista.sort(key=lambda x: x[0])
        for lead in leads:
            if plegar(lead["origen"]) in self.recuperacion:
                d, k = fecha(lead["fecha"]), lead.get("_cliente")
                antes = [p for p in previos.get(k, []) if d is None or p[0] <= d] if k else []
                if antes:
                    lead["origen"], lead["campana"] = antes[0][1], antes[0][2]
                lead["_recuperacion"] = "enlazada" if antes else ("sin_anterior" if k else "sin_cliente")
            lead.pop("_cliente", None)
            if i := identificador(lead.get("id")):
                self.origen_por_lead[i] = str(lead["origen"] or "")

    def _registro_canales(self) -> str:
        c, k = self.cuentas, self.canales
        rec = sum(c[f"recuperacion_{x}"] for x in ("enlazada", "sin_anterior", "sin_cliente"))
        texto = (f"Canal de los leads que cuentan: Meta {k['meta']}, Google Ads {k['google_ads']} (de ellos, de otras webs "
                 f"del grupo: {k['otras_webs']}), otros {k['otros']}. Recuperación: {rec} leads; enlazados con un lead "
                 f"anterior del mismo cliente: {c['recuperacion_enlazada']} (a Meta {c['recuperacion_a_meta']}, a Google "
                 f"Ads {c['recuperacion_a_google_ads']}, a otros {c['recuperacion_a_otros']}); sin enlazar: "
                 f"{c['recuperacion_sin_anterior'] + c['recuperacion_sin_cliente']} (se quedan en otros).")
        if self.recuperacion and not self.con_cliente:
            texto += " ¡Aviso! La exportación no trae el identificador del cliente (columnas.cliente): no se enlaza ninguna."
        return texto

    def csv(self) -> bytes:
        salida = io.StringIO()
        w = csv.writer(salida, lineterminator="\n")
        w.writerow(walcu.COLUMNAS)
        for (semana, origen, campana, tipo), a in sorted(self.filas.items()):
            w.writerow([semana, origen, campana, tipo] + [a[c] for c in walcu.NUMEROS])
        return salida.getvalue().encode("utf-8")

    def csv_etiquetas(self) -> bytes | None:
        """CSV de make walcu-etiqueta-cargar; None sin columnas UTM o sin leads de la web."""
        if not (self.con_utm and self.etiquetas):
            return None
        salida = io.StringIO()
        w = csv.writer(salida, lineterminator="\n")
        w.writerow(walcu_etiqueta.COLUMNAS)
        for clave, a in sorted(self.etiquetas.items()):
            w.writerow([*clave, *(a[c] for c in walcu_etiqueta.COLUMNAS[3:])])
        return salida.getvalue().encode("utf-8")

    def _registro_citas(self) -> str:
        c, e = self.cuentas, self.enlace
        cuentan = "no cuentan" if self.conc.cita_excluye_telefono else "cuentan"
        texto = (f"Citas: última actividad de presupuesto por teléfono, {c['telefono_con_negociacion']} con negociación "
                 f"({cuentan}) y {c['telefono_sin_negociacion']} sin ella (nunca cuentan). ")
        if e is None:
            return texto + ("Sin la exportación de negociaciones: solo se ha mirado «Id negociación creada».")
        n = len(e.leads)
        if e.sin_columnas:
            texto += (f"¡Aviso! La exportación de negociaciones no trae {' ni '.join(e.sin_columnas)}: no se excluye por "
                      "ahí. ")
        return texto + (
            f"Negociación por el lead y por la exportación de negociaciones: {c['cita_por_los_dos']}; solo por la "
            f"exportación: {c['cita_por_negociaciones']}; solo por el lead: {c['cita_por_campo']}. Negociaciones que no "
            f"cuentan: de empresas del grupo {e.cuentas['sede_excluida']}, de coches de otra marca "
            f"{e.cuentas['otra_marca']}; leads sin cita por tener solo de esas: {c['solo_sede_excluida']}, de ellos "
            f"{c['solo_sede_excluida_campo']} con «Id negociación creada». Negociaciones de la marca en sedes de "
            f"propio.sedes_excluidas (cuentan): {e.cuentas['en_sede_excluida']}. "
            f"Negociaciones leídas: {e.cuentas['leidas']}; sin lead de origen: {e.cuentas['sin_lead']}; segundas y "
            f"siguientes del mismo lead: {e.cuentas['repetidas']}. Leads con negociación: {n}, de ellos en la exportación "
            f"de leads: {len(self.ids_vistos & set(e.leads))}. Leads con el identificador repetido: {c['ids_repetidos']}.")

    def registro(self) -> str:
        """Solo recuentos y valores de listas del CRM que se repiten; nada que parezca un dato personal."""
        def lista(cont: Counter, minimo: int) -> str:
            vis = [(v, n) for v, n in cont.most_common() if n >= minimo and not walcu.personal(v)]
            return ", ".join(f"«{v}»: {n}" for v, n in vis) or "—"
        c = self.cuentas
        return "\n".join([
            f"Leads leídos: {c['leidos']}; de comerciales excluidos (no cuentan): {c['excluidos']}; "
            f"consultas generales, con la misma persona en llamante y vendedor (no cuentan): {c['consultas_generales']}; "
            f"de empresas del grupo con su propio marketing (no cuentan): {c['otra_empresa']}; "
            f"de sedes excluidas, por la sede (no cuentan): {c['sede_excluida']}, salvo {c['sede_excluida_con_negociacion']} "
            f"con negociación de la marca en una sede propia (cuentan); "
            f"de campañas de otras marcas (no cuentan): {c['otra_marca']}; "
            f"sin fecha válida (no cuentan): {c['sin_fecha']}; "
            f"con negociación que no cuenta como cita por su última actividad: "
            f"{c['telefono_con_negociacion'] if self.conc.cita_excluye_telefono else 0}; "
            f"tipo por el nombre de la campaña: {self.tipo_por['campana']}, por sede o equipo de VO: "
            f"{self.tipo_por['sede_equipo']}, por el tipo de vehículo solicitado: {self.tipo_por['campo']}, "
            f"por defecto ({self.tipo_defecto}): {self.tipo_por['defecto']}; "
            f"identificadores de campaña de Meta en la campaña: {c['ids_de_campana']}; "
            f"campañas omitidas por parecer un dato personal: {c['campanas_omitidas']}.",
            f"Leads de la web con fuente de Meta y medio de Google Ads (cuentan como meta): VN "
            f"{c['meta_con_medio_de_google_VN']}, VO {c['meta_con_medio_de_google_VO']}.",
            self._registro_canales(),
            self._registro_citas(),
            f"Estados: {lista(self.estados, 1)}",
            f"Tipos de vehículo: {lista(self.tipos_vistos, 1)}",
            f"Motivos de fracaso que se repiten al menos {MIN_MOSTRAR} veces: {lista(self.motivos, MIN_MOSTRAR)}",
        ])


SIN_MODELO_VENTAS = "(sin modelo)"
SIN_VENDEDOR = "(sin vendedor)"


class Negociaciones:
    """Desde la exportación de negociaciones: ventas por semana de la venta, tipo y modelo (walcu_ventas) y
    negociaciones por semana de apertura y ventas por semana de cierre, con su origen (walcu_negociaciones_semana)."""

    # Exclusiones, en este orden (la primera que casa); el registro cuenta cada una
    # Cuenta toda negociación de un coche de la marca, sea cual sea la sede (a veces se llama al cliente desde otra sede
    # y acaba comprando uno de la marca): solo quedan fuera las de empresas del grupo con su propio marketing
    MOTIVOS = (("comercial", "comerciales excluidos"),
               ("empresa", "empresas del grupo (propio.empresas_excluidas), por sede, equipo u origen"))

    def __init__(self, cfg: dict, conc: cc.Concesionario, excluidos: frozenset[str] = frozenset()):
        n = cfg["negociaciones"]
        self.conc, self.excluidos = conc, excluidos
        self.ventas = [plegar(x) for x in n.get("estados_venta") or [] if plegar(x)]
        self.tipos = {plegar(a): t for t, alias in (n.get("tipos") or {}).items() for a in alias or [] if plegar(a)}
        self.modelos = sorted({m for m in (*conc.modelos_vn, *conc.modelos_vo)}, key=lambda m: -len(m))
        self.origenes = mapa_origenes(cfg, conc)
        self.recuperacion = {plegar(x) for x in (cfg.get("recuperacion") or {}).get("origenes") or [] if plegar(x)}
        self.origen_lead: dict[str, str] = {}    # identificador del lead → su origen (de la exportación de leads)
        self.cruce = ref.cargar()
        self.canales: Counter = Counter()
        self.filas: Counter = Counter()          # (semana de la venta, tipo, modelo) → ventas
        # (semana, mes, apertura | cierre_vendida, origen, tipo, modelo) → n; el mes, el de la fecha real: una semana
        # que cruza dos meses da dos filas
        self.semana: Counter = Counter()
        self.vendedores: Counter = Counter()     # (semana, mes, vendedor, tipo, negociaciones | vendidas) → n
        self.cuentas: Counter = Counter()
        self.tipos_vistos: Counter = Counter()

    def modelo(self, valor: str) -> str:
        """Sin la marca delante y, si empieza por un modelo del catálogo, ese nombre («T-ROC 1.5 TSI» → «T-Roc»)."""
        texto = re.sub(r"\s+", " ", str(valor or "")).strip()
        marca = plegar(self.conc.marca)
        if marca and plegar(texto).startswith(marca + " "):
            texto = texto[len(self.conc.marca):].strip()
        p = plegar(texto)
        for m in self.modelos:
            q = plegar(m)
            if p == q or p.startswith(q + " "):
                return m
        if not texto or walcu.personal(texto):
            return SIN_MODELO_VENTAS
        return texto

    def vendida(self, neg: dict) -> bool:
        return any(v in plegar(neg.get("estado")) for v in self.ventas)

    def _donde(self, neg: dict):
        return [neg.get(c) for c in ("sede", "equipo", "origen")]

    def sede_excluida(self, neg: dict) -> bool:
        """De una empresa del grupo con su propio marketing (propio.empresas_excluidas: sede, equipo u origen): no cuenta
        ni da cita ni venta al lead."""
        return any(self.conc.otra_empresa(t) for t in self._donde(neg))

    def de_otra_marca(self, neg: dict) -> bool:
        """El coche es de otra marca (propio.ventas_marcas_excluidas, por la marca o el modelo)."""
        tipo = self.tipos.get(plegar(neg.get("tipo")))
        return any(self.conc.venta_de_otra_marca(t, neg.get("marca"), neg.get("modelo")) for t in ([tipo] if tipo else
                                                                                                    ("VN", "VO")))

    def motivo(self, neg: dict) -> str | None:
        """La exclusión que quita la negociación (sin mirar el coche), o None."""
        if self.excluidos and plegar(neg.get("comercial")) in self.excluidos:
            return "comercial"
        if any(self.conc.otra_empresa(t) for t in self._donde(neg)):
            return "empresa"
        return None

    def anadir(self, neg: dict) -> None:
        self.cuentas["leidas"] += 1
        vendida = self.vendida(neg)
        self.cuentas["ventas_leidas"] += vendida
        motivo = self.motivo(neg)
        tipo = None if motivo else self.tipos.get(plegar(neg.get("tipo")))
        if not motivo:
            self.tipos_vistos[plegar(neg.get("tipo")) or "(vacío)"] += 1
            if tipo is None:
                motivo = "tipo_desconocido"
            elif self.conc.venta_de_otra_marca(tipo, neg.get("marca"), neg.get("modelo")):
                motivo = f"marca_{tipo}"
        if motivo:
            self.cuentas[f"fuera_{motivo}"] += 1
            self.cuentas[f"fuera_{motivo}_vendidas"] += vendida
            return
        modelo = self.modelo(neg.get("modelo"))
        origen_crudo = neg.get("origen")
        if plegar(origen_crudo) in self.recuperacion:      # el canal del lead del que sale («ID Origen Lead»)
            original = self.origen_lead.get(identificador(neg.get("lead")))
            enlazada = bool(original) and plegar(original) not in self.recuperacion
            self.cuentas["recuperacion_enlazada" if enlazada else "recuperacion_sin_enlazar"] += 1
            origen_crudo = original if enlazada else origen_crudo
        origen = origen_escrito(origen_crudo, self.origenes, self.conc)
        self.canales[self.cruce.canal(origen, self.conc)] += 1
        vendedor = (re.sub(r"\s+", " ", str(neg.get("comercial") or "")).strip() or SIN_VENDEDOR
                    if "comercial" in neg else None)
        if "fecha_apertura" in neg:
            d = fecha(neg.get("fecha_apertura") or "")
            if d is None:
                self.cuentas["sin_fecha_apertura"] += 1
            else:
                self.semana[(lunes(d), mes(d), "apertura", origen, tipo, modelo)] += 1
                self.cuentas["abiertas"] += 1
                if vendedor:
                    self.vendedores[(lunes(d), mes(d), vendedor, tipo, "negociaciones")] += 1
        if not vendida:
            return
        d = fecha(neg.get("fecha_cierre") or "")
        if d is None:
            self.cuentas["sin_fecha"] += 1
            return
        self.filas[(lunes(d), tipo, modelo)] += 1
        self.semana[(lunes(d), mes(d), "cierre_vendida", origen, tipo, modelo)] += 1
        self.cuentas["ventas"] += 1
        if vendedor:
            self.vendedores[(lunes(d), mes(d), vendedor, tipo, "vendidas")] += 1

    def csv(self) -> bytes:
        salida = io.StringIO()
        w = csv.writer(salida, lineterminator="\n")
        w.writerow(["semana", "tipo", "modelo", "ventas"])
        for (semana, tipo, modelo), n in sorted(self.filas.items()):
            w.writerow([semana, tipo, modelo, n])
        return salida.getvalue().encode("utf-8")

    def csv_semana(self) -> bytes:
        """CSV de make walcu-negociaciones-cargar."""
        from ingesta import walcu_negociaciones
        salida = io.StringIO()
        w = csv.writer(salida, lineterminator="\n")
        w.writerow(walcu_negociaciones.COLUMNAS)
        for clave, n in sorted(self.semana.items()):
            w.writerow([*clave, n])
        return salida.getvalue().encode("utf-8")

    def csv_vendedores(self) -> bytes:
        """CSV de make walcu-vendedores-cargar: negociaciones abiertas y vendidas por semana, vendedor y tipo."""
        from ingesta import walcu_vendedores
        claves = sorted({k[:4] for k in self.vendedores})
        salida = io.StringIO()
        w = csv.writer(salida, lineterminator="\n")
        w.writerow(walcu_vendedores.COLUMNAS)
        for semana, m, vendedor, tipo in claves:
            w.writerow([semana, m, vendedor, tipo, self.vendedores[(semana, m, vendedor, tipo, "negociaciones")],
                        self.vendedores[(semana, m, vendedor, tipo, "vendidas")]])
        return salida.getvalue().encode("utf-8")

    def registro(self) -> str:
        c = self.cuentas
        tipos = ", ".join(f"«{t}» {n}" for t, n in self.tipos_vistos.most_common() if not walcu.personal(t))
        motivos = [(m, t) for m, t in self.MOTIVOS if m != "comercial" or self.excluidos]
        motivos += [("marca_VN", "coche de otra marca, VN"), ("marca_VO", "coche de otra marca, VO"),
                    ("tipo_desconocido", "tipo de negociación desconocido")]
        quitadas = "; ".join(f"{t}: {c[f'fuera_{m}']} ({c[f'fuera_{m}_vendidas']} vendidas)" for m, t in motivos)
        abiertas = (f"; abiertas que cuentan: {c['abiertas']} (sin fecha de apertura: {c['sin_fecha_apertura']})"
                    if c["abiertas"] or c["sin_fecha_apertura"] else "")
        k = self.canales
        canales = (f"\nCanal de las negociaciones que cuentan: Meta {k['meta']}, Google Ads {k['google_ads']}, otros "
                   f"{k['otros']}. De Recuperación: {c['recuperacion_enlazada']} con el canal de su lead original, "
                   f"{c['recuperacion_sin_enlazar']} sin enlazar." if sum(k.values()) else "")
        return (f"Negociaciones leídas: {c['leidas']}, {c['ventas_leidas']} vendidas. Quitadas: {quitadas}.{canales}"
                f"\nVendidas sin fecha de cierre: {c['sin_fecha']}; ventas que cuentan: {c['ventas']}{abiertas}."
                f"\nTipo negociación: {tipos or '—'}")


def lunes(d: date) -> str:
    return (d - timedelta(days=d.weekday())).isoformat()


def mes(d: date) -> str:
    """AAAA-MM de la fecha real: lo mensual se cuenta por él, nunca por la semana."""
    return f"{d:%Y-%m}"


def agregar_negociaciones(entrada: Path, cfg: dict | None = None, conc: cc.Concesionario | None = None,
                          excluidos: frozenset[str] = frozenset(), por_semana: bool = False,
                          origen_lead: dict[str, str] | None = None,
                          por_vendedor: bool = False) -> tuple[Negociaciones, list[str]]:
    """`por_semana`: hace falta la fecha y el origen de la negociación (para walcu_negociaciones_semana).
    `por_vendedor`: hacen falta además el vendedor y la fecha de apertura (para walcu_vendedor_semana)."""
    cfg = cfg or cargar_config()
    neg = Negociaciones(cfg, conc or cc.cargar(), excluidos)
    neg.origen_lead = origen_lead or {}
    columnas = dict(cfg["negociaciones"]["columnas"])
    opcionales = frozenset(cfg["negociaciones"].get("opcionales") or [])
    if neg.origen_lead:                         # para dar a Recuperación el canal de su lead original
        columnas["lead"] = cfg["negociaciones"]["columna_lead"]
        opcionales |= {"lead"}
    if por_semana:
        opcionales -= {"fecha_apertura", "origen"}
    if por_vendedor:
        opcionales -= {"fecha_apertura", "comercial"}
    elif not excluidos:
        columnas.pop("comercial", None)
    vistas: set[str] = set()
    for fila in leer(entrada, columnas, opcionales, "negociaciones"):
        vistas.update(fila)
        neg.anadir(fila)
    avisos = [f"la exportación no trae «{nombre_columna(columnas[k])}»: no se excluye por esa columna"
              for k in sorted(opcionales & set(columnas) - vistas - {"fecha_apertura"}) if neg.cuentas["leidas"]]
    return neg, avisos


def agregar(entrada: Path, cfg: dict | None = None, conc: cc.Concesionario | None = None,
            excluidos: frozenset[str] = frozenset(), negociaciones: Path | None = None) -> Agregador:
    cfg = cfg or cargar_config()
    conc = conc or cc.cargar()
    columnas = dict(cfg["columnas"])
    enlace = None
    if negociaciones:
        n = cfg["negociaciones"]
        enlace = Enlace(cfg, conc)
        cols = {"lead": n["columna_lead"],
                **{k: n["columnas"][k] for k in ("estado", "sede", "equipo", "origen", "tipo", "modelo", "marca")}}
        for fila in leer(negociaciones, cols, frozenset(n.get("opcionales") or []) | {"tipo", "modelo"},
                         "negociaciones"):
            if not enlace.cuentas["leidas"]:
                enlace.sin_columnas = [f"«{nombre_columna(cols[k])}»" for k in ("sede", "equipo") if k not in fila]
            enlace.anadir(fila)
    else:
        columnas.pop("id", None)                 # sin negociaciones que enlazar, el identificador no se lee
    ag = Agregador(cfg, conc, excluidos, enlace)
    if not conc.consultas_generales:
        columnas.pop("llamante", None)           # sin consultas generales, quién llama no se lee
        if not excluidos:
            columnas.pop("comercial", None)      # sin excluidos, la columna del comercial no se lee
    if not ag.recuperacion:
        columnas.pop("cliente", None)            # sin Recuperación que enlazar, el cliente no se lee
    leads = []
    for lead in leer(entrada, columnas, frozenset(cfg.get("opcionales") or []), "leads"):
        ag.con_cliente = ag.con_cliente or "cliente" in lead
        lead["_cliente"] = ag.clave_cliente(lead.pop("cliente", None))      # el identificador en claro no se guarda
        leads.append(lead)
    ag.recuperar(leads)
    for lead in leads:
        ag.anadir(lead)
    if enlace and not (ag.ids_vistos & (set(enlace.leads) | enlace.con_excluida)):
        raise ErrorExportacion("ninguna negociación casa con un lead: revisa columnas.id y negociaciones.columna_lead de "
                               "config/walcu_export.yaml")
    return ag


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("entrada", type=Path, nargs="?")
    parser.add_argument("salida", type=Path, nargs="?")
    parser.add_argument("--excluidos", type=Path, default=None,
                        help=f"comerciales excluidos, uno por línea (por defecto {EXCLUIDOS}, si existe)")
    parser.add_argument("--negociaciones", type=Path, 
                        help="exportación de negociaciones: qué leads tienen negociación (y, con --ventas, las ventas)")
    parser.add_argument("--ventas", type=Path, help="con --negociaciones: CSV de ventas que se escribe")
    parser.add_argument("--negociaciones-semana", type=Path, dest="semana",
                        help="con --negociaciones: CSV de negociaciones por semana de apertura y de cierre que se escribe")
    parser.add_argument("--vendedores", type=Path,
                        help="con --negociaciones: CSV de negociaciones y vendidas por semana y vendedor que se escribe")
    args = parser.parse_args(argv)
    if (args.ventas or args.semana or args.vendedores) and not args.negociaciones:
        parser.error("con --ventas, --negociaciones-semana o --vendedores hace falta --negociaciones")
    if args.negociaciones and not args.entrada:
        return _main_negociaciones(args)
    if not (args.entrada and args.salida):
        parser.error("hacen falta ENTRADA y SALIDA (o --negociaciones FICHERO con --ventas o --negociaciones-semana)")
    try:
        ag = agregar(args.entrada, excluidos=leer_excluidos(args.excluidos), negociaciones=args.negociaciones)
        contenido = ag.csv()
        v = walcu.validar(contenido)              # la misma validación que en el servidor
        etiquetas = ag.csv_etiquetas()
        if etiquetas is not None:
            walcu_etiqueta.validar(etiquetas)
        ventas = _preparar_ventas(args, ag.origen_por_lead) if args.ventas or args.semana or args.vendedores else None
    except (ErrorExportacion, walcu.ErrorWalcu, OSError, zipfile.BadZipFile, KeyError) as exc:
        print(f"No se ha escrito nada: {type(exc).__name__ if isinstance(exc, KeyError) else exc}", file=sys.stderr)
        return 1
    args.salida.write_bytes(contenido)
    print(ag.registro())
    if ag.cuentas["otra_empresa"]:
        print(f"Aviso: {ag.cuentas['otra_empresa']} leads de empresas del grupo con su propio marketing excluidos "
              "(propio.empresas_excluidas de config/concesionario.yaml, en sede, equipo u origen).")
    if ag.cuentas["otra_marca"]:
        print(f"Aviso: {ag.cuentas['otra_marca']} leads de campañas de otras marcas excluidos "
              "(prefijos_excluidos y palabras_excluidas de config/concesionario.yaml).")
    print(f"Escrito {args.salida.name}: {len(v.filas)} filas." + "".join(f"\nAviso: {a}." for a in v.avisos))
    print(f"Para cargarlo en el servidor: make walcu-cargar FICHERO=<ruta en el servidor>/{args.salida.name}")
    if etiquetas is None:
        print("Sin CSV de etiquetas de la web: la exportación no trae las columnas UTM o no hay leads de la web.")
    else:
        otro = args.salida.with_name(f"{args.salida.stem}_web_etiqueta.csv")
        otro.write_bytes(etiquetas)
        print(f"Escrito {otro.name}. En el servidor: make walcu-etiqueta-cargar FICHERO=<ruta en el servidor>/{otro.name}")
    if ventas:
        _escribir_ventas(args, *ventas)
    return 0


def _preparar_ventas(args, origen_lead: dict[str, str] | None = None):
    """La exportación de negociaciones, agregada y validada como en el servidor: (neg, avisos, [(ruta, contenido,
    cómo se carga)])."""
    from ingesta import walcu_negociaciones, walcu_vendedores, walcu_ventas
    neg, avisos = agregar_negociaciones(args.negociaciones, excluidos=leer_excluidos(args.excluidos),
                                        por_semana=bool(args.semana), origen_lead=origen_lead,
                                        por_vendedor=bool(args.vendedores))
    salidas = []
    if args.ventas:
        v = walcu_ventas.validar(neg.csv())
        avisos += v.avisos
        salidas.append((args.ventas, neg.csv(), "walcu-ventas-cargar",
                        f"{len(v.filas)} filas, {sum(f['ventas'] for f in v.filas)} ventas, de la semana del "
                        f"{v.desde:%d-%m-%Y} a la del {v.hasta:%d-%m-%Y}"))
    if args.semana:
        filas = walcu_negociaciones.validar(neg.csv_semana())
        semanas = sorted({f["semana"] for f in filas})
        salidas.append((args.semana, neg.csv_semana(), "walcu-negociaciones-cargar",
                        f"{len(filas)} filas, de la semana del {semanas[0]:%d-%m-%Y} a la del {semanas[-1]:%d-%m-%Y}"))
    if args.vendedores:
        filas = walcu_vendedores.validar(neg.csv_vendedores())
        semanas = sorted({f["semana"] for f in filas})
        salidas.append((args.vendedores, neg.csv_vendedores(), "walcu-vendedores-cargar",
                        f"{len(filas)} filas, {len({f['vendedor'] for f in filas})} vendedores, de la semana del "
                        f"{semanas[0]:%d-%m-%Y} a la del {semanas[-1]:%d-%m-%Y}"))
    return neg, avisos, salidas


def _main_negociaciones(args) -> int:
    if not (args.ventas or args.semana or args.vendedores):
        print("Con --negociaciones hace falta --ventas SALIDA.csv, --negociaciones-semana SALIDA.csv o --vendedores "
              "SALIDA.csv", file=sys.stderr)
        return 1
    try:
        ventas = _preparar_ventas(args)
    except (ErrorExportacion, walcu.ErrorWalcu, OSError, zipfile.BadZipFile, KeyError) as exc:
        print(f"No se ha escrito nada: {type(exc).__name__ if isinstance(exc, KeyError) else exc}", file=sys.stderr)
        return 1
    _escribir_ventas(args, *ventas)
    return 0


def _escribir_ventas(args, neg, avisos, salidas) -> None:
    for ruta, contenido, _, _ in salidas:
        ruta.write_bytes(contenido)
    print(neg.registro())
    for a in avisos:
        print(f"Aviso: {a}.")
    for ruta, _, orden, texto in salidas:
        print(f"Escrito {ruta.name}: {texto}.")
        print(f"Para cargarlo en el servidor: make {orden} FICHERO=<ruta en el servidor>/{ruta.name}")


if __name__ == "__main__":
    sys.exit(main())
