"""Las negociaciones y las ventas de Walcu, también por mes de la fecha real (no solo por semana).

Las cifras mensuales de Dirección se sacaban de semanas (cada una, en el mes de su jueves): una semana que cruza el fin
de mes se contaba entera en un mes, y las ventas se concentran el último día del mes. Ahora:

- walcu_negociaciones_semana y walcu_vendedor_semana llevan `mes` (el día 1 del mes de la fecha real de apertura o de
  cierre). Una semana que cruza dos meses va en dos filas, una por mes. NULL: carga antigua, sin mes (se cuenta en el
  mes de su jueves, como antes). El mes tiene que tocar algún día de la semana.
- La unicidad de cada carga pasa a incluir el mes. Las vistas _vigente se rehacen para llevar la columna nueva (siguen
  dando, para cada semana, su última carga).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-08
"""

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

TABLAS = {"walcu_negociaciones_semana": "fecha, origen, tipo, modelo",
          "walcu_vendedor_semana": "vendedor, tipo"}


def _upgrade(tabla: str, resto: str) -> str:
    return f"""
ALTER TABLE {tabla} ADD COLUMN mes date
    CHECK (mes IS NULL OR (extract(day FROM mes) = 1 AND mes <= semana + 6 AND mes + interval '1 month' > semana));
DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = '{tabla}'::regclass AND contype = 'u' LOOP
        EXECUTE format('ALTER TABLE {tabla} DROP CONSTRAINT %I', c);
    END LOOP;
END $$;
CREATE UNIQUE INDEX {tabla}_unica ON {tabla} (run_id, semana, coalesce(mes, DATE '0001-01-01'), {resto});
CREATE OR REPLACE VIEW {tabla}_vigente AS
    SELECT w.* FROM {tabla} w
    JOIN (SELECT DISTINCT ON (semana) semana, run_id FROM {tabla}
          ORDER BY semana, fecha_carga DESC, id DESC) u
      ON u.semana = w.semana AND u.run_id = w.run_id;
"""


def _downgrade(tabla: str, resto: str) -> str:
    return f"""
DROP VIEW IF EXISTS {tabla}_vigente;
DROP INDEX IF EXISTS {tabla}_unica;
ALTER TABLE {tabla} DROP COLUMN IF EXISTS mes;
ALTER TABLE {tabla} ADD UNIQUE (run_id, semana, {resto});
CREATE VIEW {tabla}_vigente AS
    SELECT w.* FROM {tabla} w
    JOIN (SELECT DISTINCT ON (semana) semana, run_id FROM {tabla}
          ORDER BY semana, fecha_carga DESC, id DESC) u
      ON u.semana = w.semana AND u.run_id = w.run_id;
"""


def upgrade() -> None:
    for tabla, resto in TABLAS.items():
        op.execute(_upgrade(tabla, resto))


def downgrade() -> None:
    # Una carga con semanas partidas en dos meses no cabe en la unicidad antigua: bajar solo sin esas cargas
    for tabla, resto in TABLAS.items():
        op.execute(_downgrade(tabla, resto))
