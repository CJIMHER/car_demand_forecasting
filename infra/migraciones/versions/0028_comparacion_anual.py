"""Comparación anual por fechas: negociaciones de Walcu por semana de apertura y de cierre, y su tabla del panel.

- walcu_negociaciones_semana: negociaciones por semana de apertura y ventas por semana de cierre, con origen, tipo y
  modelo (make walcu-negociaciones-cargar), solo recuentos. Solo añadir; walcu_negociaciones_semana_vigente da, para
  cada semana, su última carga.
- panel_comparacion_anual (contrato del panel): año anterior frente al año en curso por fechas de calendario, por
  canal (Meta, Google Ads) y tipo; la rehace ingesta/comparacion_anual.py.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-04
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

UPGRADE = """
CREATE TABLE walcu_negociaciones_semana (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fecha_carga    timestamptz   NOT NULL,
    run_id         text          NOT NULL,
    fichero_origen text          NOT NULL,
    huella_fichero text          NOT NULL,
    semana         date          NOT NULL CHECK (extract(isodow FROM semana) = 1),
    fecha          text          NOT NULL CHECK (fecha IN ('apertura', 'cierre_vendida')),
    origen         text          NOT NULL,
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO')),
    modelo         text          NOT NULL,
    n              integer       NOT NULL CHECK (n >= 0),
    UNIQUE (run_id, semana, fecha, origen, tipo, modelo)
);
CREATE INDEX walcu_negociaciones_semana_semana ON walcu_negociaciones_semana (semana, fecha_carga DESC, id DESC);
CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON walcu_negociaciones_semana FOR EACH ROW
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON walcu_negociaciones_semana FOR EACH STATEMENT
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE VIEW walcu_negociaciones_semana_vigente AS
    SELECT w.* FROM walcu_negociaciones_semana w
    JOIN (SELECT DISTINCT ON (semana) semana, run_id FROM walcu_negociaciones_semana
          ORDER BY semana, fecha_carga DESC, id DESC) u
      ON u.semana = w.semana AND u.run_id = w.run_id;

CREATE TABLE panel_comparacion_anual (
    dia                   date        NOT NULL,           -- día de corte del año en curso
    origen                text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at          timestamptz NOT NULL DEFAULT now(),
    anio                  integer     NOT NULL,
    periodo               text        NOT NULL CHECK (periodo IN ('completo', 'hasta_dia')),
    desde                 date        NOT NULL,
    hasta                 date        NOT NULL CHECK (hasta >= desde),
    canal                 text        NOT NULL CHECK (canal IN ('meta', 'google_ads')),
    tipo                  text        NOT NULL CHECK (tipo IN ('VN', 'VO', 'sin_asignar')),
    -- NULL: sin datos de esa fuente en el periodo (no es 0)
    gasto_cents           bigint      CHECK (gasto_cents >= 0),
    fuente_gasto          text        CHECK (fuente_gasto IN ('api', 'facturas', 'gasto_real')),
    leads                 integer     CHECK (leads >= 0),
    negociaciones         integer     CHECK (negociaciones >= 0),
    ventas                integer     CHECK (ventas >= 0),
    semanas               integer     NOT NULL CHECK (semanas >= 0),
    semanas_walcu         integer     NOT NULL CHECK (semanas_walcu >= 0),
    semanas_negociaciones integer     NOT NULL CHECK (semanas_negociaciones >= 0),
    PRIMARY KEY (origen, dia, anio, periodo, canal, tipo)
);
GRANT SELECT ON panel_comparacion_anual TO cdf_panel;
"""

DOWNGRADE = """
DROP TABLE IF EXISTS panel_comparacion_anual;
DROP VIEW IF EXISTS walcu_negociaciones_semana_vigente;
DROP TABLE IF EXISTS walcu_negociaciones_semana;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
