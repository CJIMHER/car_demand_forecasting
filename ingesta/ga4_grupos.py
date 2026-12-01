"""Grupos de canal de GA4 (grupos_ga4 de config/ga4_intencion.yaml): google_ads, meta, organico_google, directo y otros,
por la agrupación de canales por defecto (sessionDefaultChannelGroup), la fuente y el medio. El primero que casa se
queda la sesión; si ninguno casa, «otros». Separan lo que los canales antiguos mezclan en «pagado»."""

from __future__ import annotations

from dataclasses import dataclass

from ingesta.campanas import plegar
from ingesta.canales import palabras
from ingesta.concesionario import ErrorConfiguracion

GOOGLE_ADS, OTROS = "google_ads", "otros"
NOMBRES = (GOOGLE_ADS, "meta", "organico_google", "directo")
TODOS = (*NOMBRES, OTROS)
DIMENSION = {"canal_ga4": "sessionDefaultChannelGroup", "fuente": "sessionSource", "medio": "sessionMedium"}
CLAVES = (*DIMENSION, "fuente_palabra")


@dataclass(frozen=True)
class Grupos:
    reglas: tuple[tuple[str, tuple[dict[str, tuple[str, ...]], ...]], ...]        # (grupo, condiciones)

    def grupo(self, fuente: str | None, medio: str | None, canal_ga4: str | None) -> str:
        valor = {"canal_ga4": {plegar(canal_ga4)}, "fuente": {plegar(fuente)}, "medio": {plegar(medio)},
                 "fuente_palabra": palabras(fuente)}
        for nombre, condiciones in self.reglas:
            if any(all(valor[k] & {plegar(v) for v in vs} for k, vs in c.items()) for c in condiciones):
                return nombre
        return OTROS

    def filtro_google_ads(self) -> dict:
        """dimensionFilter de la API con las condiciones de google_ads: la petición por campaña solo trae lo suyo."""
        condiciones = next(c for n, c in self.reglas if n == GOOGLE_ADS)
        return o_filtro([y_filtro([en(DIMENSION[k], vs) for k, vs in c.items()]) for c in condiciones])


def en(dimension: str, valores) -> dict:
    return {"filter": {"fieldName": dimension, "inListFilter": {"values": sorted(valores), "caseSensitive": False}}}


def y_filtro(filtros: list[dict]) -> dict:
    return filtros[0] if len(filtros) == 1 else {"andGroup": {"expressions": filtros}}


def o_filtro(filtros: list[dict]) -> dict:
    return filtros[0] if len(filtros) == 1 else {"orGroup": {"expressions": filtros}}


def cargar(cfg) -> Grupos:
    def error(que: str) -> ErrorConfiguracion:
        return ErrorConfiguracion(f"config/ga4_intencion.yaml: grupos_ga4: {que}")

    if not isinstance(cfg, dict) or set(cfg) != set(NOMBRES):
        raise error("tiene que tener exactamente " + ", ".join(NOMBRES))
    if list(cfg).index("meta") > list(cfg).index(GOOGLE_ADS):
        raise error("meta va delante de google_ads (la fuente manda sobre el medio)")
    reglas = []
    for nombre, condiciones in cfg.items():
        if not isinstance(condiciones, list) or not condiciones:
            raise error(f"«{nombre}» lleva una lista de condiciones")
        for c in condiciones:
            if not isinstance(c, dict) or not c or set(c) - set(CLAVES) or not all(isinstance(v, list) and v for v in
                                                                                  c.values()):
                raise error(f"cada condición de «{nombre}» lleva listas en {', '.join(CLAVES)}")
            if nombre == GOOGLE_ADS and "fuente_palabra" in c:
                raise error("«google_ads» no admite fuente_palabra: sus condiciones van también en el filtro de la API")
        reglas.append((nombre, tuple({k: tuple(str(x) for x in v) for k, v in c.items()} for c in condiciones)))
    return Grupos(tuple(reglas))
