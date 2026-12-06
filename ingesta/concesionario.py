"""Datos del concesionario de esta instancia, leídos de config/concesionario.yaml.

Una instancia, un concesionario: nada propio de un concesionario concreto (nombre, código,
provincia, marca, textos del panel, umbrales) va en el código ni en las plantillas; sale de aquí.
La ruta del fichero se puede cambiar con CDF_CONCESIONARIO.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from ingesta.provincias import PROVINCIAS, comunidad

RAIZ = Path(__file__).resolve().parent.parent


class ErrorConfiguracion(Exception):
    pass


# Fuentes de la web de la marca que se pueden poner en pausa (fuentes_en_pausa): los tres scrapers de stock y
# las fichas de color. Con una en pausa no se carga ni se comprueba (se anota «en_pausa» en fuentes_estado),
# no salta «Fuente caída» y el panel avisa de hasta cuándo hay datos.
FUENTES_WEB = ("vo", "vn", "vn_otros", "colores")


@dataclass(frozen=True)
class Pausa:
    fuente: str
    desde: date
    motivo: str      # solo lo ve el técnico (Estado de las fuentes y el resumen diario)


@dataclass(frozen=True)
class Concesionario:
    nombre: str                       # nombre comercial
    nombre_panel: str                 # cabecera del panel (p. ej. «<marca> <ciudad>»)
    marca: str
    dealer_ids: tuple[str, ...]
    provincia_codigo: str
    provincia: str
    comunidad_codigo: str
    comunidad: str
    provincias_comunidad: tuple[str, ...]
    n_minimo_medianas: int            # por debajo, precio y días se muestran atenuados
    n_minimo_porcentaje: int          # variación a 7 días: porcentaje solo si hace 7 días había al menos estos
    objetivo_antiguedad_dias: int = 60  # Dirección: antigüedad media del stock frente a este objetivo
    modelos_vn: tuple[str, ...] = ()  # modelos de la marca (datos de ejemplo del panel)
    modelos_vo: tuple[str, ...] = ()
    n_minimo_mostrar: int = 3         # segmentos: por debajo, «—» y «pocos anuncios» en vez de la cifra
    # Segmentos de VO: tramos (hasta inclusive o None en el último, etiqueta). Vacíos si la
    # configuración no los trae: entonces no se calcula la matriz de antigüedad y km.
    tramos_antiguedad: tuple[tuple[int | None, str], ...] = ()
    tramos_km: tuple[tuple[int | None, str], ...] = ()
    # Zona cercana: la provincia propia y las de propio.provincias_cercanas (criterios de Meta, regla e;
    # zona «cercana» de Mercado). Sin provincias cercanas, solo la propia.
    provincias_cercanas: tuple[str, ...] = ()
    # Dominio de la web propia, tal como aparece como origen de los leads en Walcu (scripts/walcu_agregar.py)
    web: str = ""
    # Campañas de otras marcas del grupo (Walcu y Meta las traen mezcladas). Sin mayúsculas ni tildes:
    # - prefijos_excluidos: la PRIMERA palabra del nombre, seguida de su etiqueta entre corchetes
    #   («AU [VN] …», «SE[VO] …»), que es como el grupo nombra las campañas de cada marca. Así «Se acaba el
    #   stock» o «Semana del SUV» no caen;
    # - palabras_excluidas: una palabra entera en cualquier posición («EXT SK [2026] …», «… 2025-SK»,
    #   «3-dias-de-ocasion-audi»). Cualquier carácter que no sea letra ni número separa palabras.
    prefijos_excluidos: tuple[str, ...] = ()
    palabras_excluidas: tuple[str, ...] = ()
    # Empresas del grupo con su propio marketing: sus leads (sede, equipo u origen que contiene uno de estos
    # textos) y sus campañas no cuentan
    empresas_excluidas: tuple[str, ...] = ()
    # Ciudad del concesionario: la usan los mensajes de acción de Marketing (config/mensajes_marketing.yaml,
    # «{ciudad}»). Sin ella, la provincia.
    ciudad: str = ""
    # Fuentes en pausa (fuentes_en_pausa), por nombre
    pausas: tuple[Pausa, ...] = ()
    # Orígenes de Walcu que cuentan como Google Ads, y si la web con etiqueta UTM de Meta pasa a Meta (google_ads)
    gads_origenes: tuple[str, ...] = ()
    gads_patrones: tuple[str, ...] = ()         # «*.grupoavisa.com»
    gads_meta_a_meta: bool = False
    # Cita: True, la negociación con presupuesto por teléfono como última actividad no cuenta; False, sí
    cita_excluye_telefono: bool = True
    # Exclusiones de scripts/walcu_agregar.py: personas (sus palabras ordenadas), textos de sede u origen, y marcas por
    # tipo que no entran en las ventas por fecha de cierre
    consultas_generales: tuple[tuple[str, ...], ...] = ()
    sedes_excluidas: tuple[str, ...] = ()
    marcas_excluidas_vn: tuple[str, ...] = ()
    marcas_excluidas_vo: tuple[str, ...] = ()

    def pausa(self, fuente: str) -> Pausa | None:
        return next((p for p in self.pausas if p.fuente == fuente), None)

    def otra_empresa(self, texto: str | None) -> bool:
        """El texto (sede, equipo, origen o nombre de campaña) contiene una de empresas_excluidas."""
        t = _plegar(texto)
        return bool(t) and any(e in t for e in self.empresas_excluidas)

    @property
    def hay_google_ads(self) -> bool:
        return bool(self.gads_origenes or self.gads_patrones)

    def es_google_ads(self, origen: str | None) -> bool:
        """El origen de Walcu es de Google Ads: una web del grupo o «Google Ads» (google_ads.origenes y patrones)."""
        o = _plegar(origen)
        return bool(o) and (o in self.gads_origenes or any(fnmatch.fnmatchcase(o, p) for p in self.gads_patrones))

    def consulta_general(self, llamante: str | None, vendedor: str | None) -> bool:
        """La misma persona de consultas_generales está en los dos campos."""
        p = persona(llamante)
        return p in self.consultas_generales and p == persona(vendedor)

    def sede_excluida(self, texto: str | None) -> bool:
        t = _plegar(texto)
        return any(s in t for s in self.sedes_excluidas)

    def venta_de_otra_marca(self, tipo: str, marca: str | None, modelo: str | None) -> bool:
        marcas = {"VN": self.marcas_excluidas_vn, "VO": self.marcas_excluidas_vo}.get(tipo, ())
        return any(p in marcas for t in (marca, modelo) for p in _PALABRA.findall(_plegar(t)))

    def sede_de_otra_marca(self, texto: str | None) -> bool:
        """La sede o el equipo nombra una marca excluida y no la propia."""
        t = set(_PALABRA.findall(_plegar(texto)))
        return bool(t & {*self.marcas_excluidas_vn, *self.marcas_excluidas_vo}) and \
            not set(_PALABRA.findall(_plegar(self.marca))) <= t

    def otra_marca(self, campana: str | None) -> bool:
        """La campaña es de otra marca del grupo (prefijos_excluidos o palabras_excluidas)."""
        if not self.prefijos_excluidos and not self.palabras_excluidas:
            return False
        texto = _plegar(campana)
        if any(p in self.palabras_excluidas for p in _PALABRA.findall(texto)):
            return True
        m = _PREFIJO.match(texto)
        return bool(m and m.group(1) in self.prefijos_excluidos)

    @property
    def zona_cercana(self) -> tuple[str, ...]:
        return (self.provincia_codigo,) + tuple(p for p in self.provincias_cercanas if p != self.provincia_codigo)

    @property
    def zona_cercana_nombre(self) -> str:
        nombres = [PROVINCIAS[p] for p in self.zona_cercana]
        return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def ruta() -> Path:
    return Path(os.environ.get("CDF_CONCESIONARIO", RAIZ / "config" / "concesionario.yaml"))


def cargar(fichero: Path | None = None) -> Concesionario:
    cfg = yaml.safe_load((fichero or ruta()).read_text(encoding="utf-8")) or {}
    propio = cfg.get("propio") or {}
    panel = cfg.get("panel") or {}
    faltan = [c for c in ("nombre", "nombre_panel", "marca", "provincia_codigo", "dealer_ids") if not propio.get(c)]
    if faltan:
        raise ErrorConfiguracion(f"config/concesionario.yaml: faltan en «propio» {', '.join(faltan)}")
    prov = str(propio["provincia_codigo"]).strip().zfill(2)
    if prov not in PROVINCIAS:
        raise ErrorConfiguracion(f"config/concesionario.yaml: provincia_codigo {prov!r} no es un código INE (01–52)")
    ccaa_codigo, ccaa, provincias = comunidad(prov)
    cercanas = tuple(str(c).strip().zfill(2) for c in (propio.get("provincias_cercanas") or []))
    if any(c not in PROVINCIAS for c in cercanas):
        raise ErrorConfiguracion("config/concesionario.yaml: provincias_cercanas lleva un código que no es INE (01–52)")
    return Concesionario(
        nombre=str(propio["nombre"]),
        nombre_panel=str(propio["nombre_panel"]),
        marca=str(propio["marca"]),
        dealer_ids=tuple(str(i).strip().upper() for i in propio["dealer_ids"] if str(i).strip()),
        provincia_codigo=prov,
        provincia=PROVINCIAS[prov],
        comunidad_codigo=ccaa_codigo,
        comunidad=ccaa,
        provincias_comunidad=provincias,
        n_minimo_medianas=int(panel.get("n_minimo_medianas", 5)),
        n_minimo_porcentaje=int(panel.get("n_minimo_porcentaje", 10)),
        objetivo_antiguedad_dias=int(panel.get("objetivo_antiguedad_dias", 60)),
        modelos_vn=_lista((cfg.get("modelos") or {}).get("VN")),
        modelos_vo=_lista((cfg.get("modelos") or {}).get("VO")),
        n_minimo_mostrar=int(panel.get("n_minimo_mostrar", 3)),
        tramos_antiguedad=_tramos(cfg, "antiguedad_anios"),
        tramos_km=_tramos(cfg, "km"),
        provincias_cercanas=cercanas,
        web=str(propio.get("web") or "").strip(),
        prefijos_excluidos=_marcas(propio, "prefijos_excluidos"),
        palabras_excluidas=_marcas(propio, "palabras_excluidas"),
        empresas_excluidas=tuple(dict.fromkeys(_plegar(e) for e in propio.get("empresas_excluidas") or []
                                               if _plegar(e))),
        ciudad=str(propio.get("ciudad") or "").strip() or PROVINCIAS[prov],
        pausas=tuple(_pausas(cfg).values()),
        **_google_ads(cfg),
        cita_excluye_telefono=_cita(cfg),
        **_exclusiones_walcu(propio),
    )


def fuentes_en_pausa(fichero: Path | None = None) -> dict[str, Pausa]:
    """{fuente: Pausa} de fuentes_en_pausa en config/concesionario.yaml (vacío si no hay ninguna).

    Solo lee esa clave: la ingesta la usa sin validar el resto del fichero."""
    return _pausas(yaml.safe_load((fichero or ruta()).read_text(encoding="utf-8")) or {})


def _pausas(cfg: dict) -> dict[str, Pausa]:
    bruto = cfg.get("fuentes_en_pausa") or {}
    if not isinstance(bruto, dict):
        raise ErrorConfiguracion("config/concesionario.yaml: fuentes_en_pausa tiene que ser {fuente: {desde, motivo}}")
    pausas = {}
    for fuente, valor in bruto.items():
        fuente = str(fuente).strip()
        if fuente not in FUENTES_WEB:
            raise ErrorConfiguracion(f"config/concesionario.yaml: fuentes_en_pausa: {fuente!r} no es una fuente que "
                                     f"se pueda pausar ({', '.join(FUENTES_WEB)})")
        valor = valor or {}
        desde, motivo = valor.get("desde"), str(valor.get("motivo") or "").strip()
        if isinstance(desde, str):
            try:
                desde = date.fromisoformat(desde.strip())
            except ValueError:
                desde = None
        if not isinstance(desde, date) or not motivo:
            raise ErrorConfiguracion(f"config/concesionario.yaml: fuentes_en_pausa.{fuente} lleva «desde» (AAAA-MM-DD) "
                                     "y «motivo»")
        pausas[fuente] = Pausa(fuente, desde, motivo)
    return pausas


def _cita(cfg: dict) -> bool:
    valor = cfg.get("cita_excluye_presupuesto_telefono", True)
    if not isinstance(valor, bool):
        raise ErrorConfiguracion("config/concesionario.yaml: cita_excluye_presupuesto_telefono es true o false")
    return valor


def persona(nombre: str | None) -> tuple[str, ...]:
    """Palabras del nombre sin mayúsculas ni tildes y ordenadas: igual en cualquier orden de nombre y apellidos."""
    return tuple(sorted(_PALABRA.findall(_plegar(nombre))))


def _exclusiones_walcu(propio: dict) -> dict:
    def textos(valor, clave: str) -> list[str]:
        valor = [] if valor is None else valor
        if not isinstance(valor, list) or not all(isinstance(v, str) and _PALABRA.search(_plegar(v)) for v in valor):
            raise ErrorConfiguracion(f"config/concesionario.yaml: {clave} es una lista de textos")
        return valor

    marcas = propio.get("ventas_marcas_excluidas") or {}
    if not isinstance(marcas, dict) or set(marcas) - {"VN", "VO"}:
        raise ErrorConfiguracion("config/concesionario.yaml: ventas_marcas_excluidas lleva listas en VN y VO")
    for t in marcas:
        textos(marcas[t], f"ventas_marcas_excluidas.{t}")
    return {"consultas_generales": tuple(dict.fromkeys(
                persona(n) for n in textos(propio.get("consultas_generales"), "consultas_generales"))),
            "sedes_excluidas": tuple(dict.fromkeys(
                _plegar(s) for s in textos(propio.get("sedes_excluidas"), "sedes_excluidas"))),
            "marcas_excluidas_vn": _marcas(marcas, "VN"), "marcas_excluidas_vo": _marcas(marcas, "VO")}


def _google_ads(cfg: dict) -> dict:
    g = cfg.get("google_ads") or {}
    origenes = (g.get("origenes") or []) if isinstance(g, dict) else None
    patrones = (g.get("patrones") or []) if isinstance(g, dict) else None
    a_meta = g.get("web_etiquetada_meta_a_meta", False) if isinstance(g, dict) else None
    if not isinstance(origenes, list) or not isinstance(patrones, list) or not isinstance(a_meta, bool):
        raise ErrorConfiguracion("config/concesionario.yaml: google_ads lleva «origenes» y «patrones» (listas) y "
                                 "«web_etiquetada_meta_a_meta» (true o false)")
    return {"gads_origenes": tuple(dict.fromkeys(_plegar(o) for o in origenes if _plegar(o))),
            "gads_patrones": tuple(dict.fromkeys(_plegar(p) for p in patrones if _plegar(p))),
            "gads_meta_a_meta": a_meta}


def _marcas(propio: dict, clave: str) -> tuple[str, ...]:
    valores = tuple(dict.fromkeys(_plegar(p) for p in propio.get(clave) or [] if _plegar(p)))
    if any(not _PALABRA.fullmatch(v) for v in valores):
        raise ErrorConfiguracion(f"config/concesionario.yaml: {clave} lleva algo que no es una sola palabra")
    return valores


_PALABRA = re.compile(r"[^\W_]+")                   # letras y números; «-», «_», «[», «]»… separan
_PREFIJO = re.compile(r"\s*([^\W_]+)\s*\[")         # primera palabra seguida de su etiqueta entre corchetes


def _plegar(texto) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).casefold().split())


def _tramos(cfg: dict, clave: str) -> tuple[tuple[int | None, str], ...]:
    """Tramos de segmentos.<clave>: cada uno con «hasta» (inclusive) y «etiqueta»; el último, sin «hasta»."""
    lista = (cfg.get("segmentos") or {}).get(clave) or []
    tramos, anterior = [], None
    for i, t in enumerate(lista):
        hasta = t.get("hasta")
        etiqueta = str(t.get("etiqueta") or "").strip()
        ultimo = i == len(lista) - 1
        if not etiqueta or (hasta is None) != ultimo:
            raise ErrorConfiguracion(f"config/concesionario.yaml: segmentos.{clave}: cada tramo lleva etiqueta y "
                                     "«hasta», salvo el último, que no lleva «hasta»")
        if hasta is not None:
            hasta = int(hasta)
            if anterior is not None and hasta <= anterior:
                raise ErrorConfiguracion(f"config/concesionario.yaml: segmentos.{clave}: «hasta» tiene que crecer")
            anterior = hasta
        tramos.append((hasta, etiqueta))
    return tuple(tramos)


def _lista(valor) -> tuple[str, ...]:
    return tuple(str(v).strip() for v in (valor or []) if str(v).strip())
