"""Modelo a modelo y calidad del clic de Google Ads (contrato del panel).

- panel_modelo: oferta, demanda y tendencia de cada modelo por tipo (ingesta/modelos.py): Ventas «Modelo a modelo» y
  los candidatos para las próximas campañas de Marketing (subpestaña Tendencia).
- panel_gads_campana: calidad del clic por campaña de Google Ads en GA4, del último trimestre cargado (ingesta/gads.py).

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-06
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

ENTEROS = "\n".join(f"    {c} integer CHECK ({c} >= 0)," for c in (
    "stock_propio", "stock_mercado", "ventas_6m", "leads_4s", "leads_4s_ant", "leads_anio", "negociaciones_4s",
    "negociaciones_4s_ant", "negociaciones_anio", "ventas_4s", "ventas_4s_ant", "ventas_anio"))

UPGRADE = f"""
CREATE TABLE panel_modelo (
    dia                  date        NOT NULL,
    origen               text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at         timestamptz NOT NULL DEFAULT now(),
    tipo                 text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    modelo               text        NOT NULL,
    -- NULL: sin datos de esa fuente (no es 0)
{ENTEROS}
    precio_propio_cents  bigint      CHECK (precio_propio_cents > 0),     -- mediana de nuestros anuncios
    precio_mercado_cents bigint      CHECK (precio_mercado_cents > 0),    -- mediana del mercado (provincia)
    mercado_dia          date,                                            -- de cuándo son el stock y los precios
    walcu_hasta          date,                                            -- último día de las semanas de leads
    negociaciones_hasta  date,
    atencion_4s          numeric     CHECK (atencion_4s >= 0),            -- Google Trends: media de 4 semanas
    atencion_12s         numeric     CHECK (atencion_12s >= 0),           -- y de las 12 anteriores
    trends_dia           date,
    PRIMARY KEY (origen, dia, tipo, modelo)
);
CREATE TABLE panel_gads_campana (
    dia                  date        NOT NULL,           -- último día del trimestre de GA4
    origen               text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at         timestamptz NOT NULL DEFAULT now(),
    desde                date        NOT NULL,
    hasta                date        NOT NULL CHECK (hasta >= desde),
    tipo                 text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    campana              text        NOT NULL,
    sesiones             integer     NOT NULL CHECK (sesiones >= 0),
    sesiones_interaccion integer     NOT NULL CHECK (sesiones_interaccion >= 0),
    tiempo_interaccion   numeric     NOT NULL CHECK (tiempo_interaccion >= 0),   -- segundos
    eventos_lead         integer     NOT NULL CHECK (eventos_lead >= 0),
    PRIMARY KEY (origen, dia, tipo, campana)
);
GRANT SELECT ON panel_modelo, panel_gads_campana TO cdf_panel;
"""

DOWNGRADE = """
DROP TABLE IF EXISTS panel_gads_campana;
DROP TABLE IF EXISTS panel_modelo;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
