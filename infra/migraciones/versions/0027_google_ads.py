"""Google Ads: facturas del proveedor, etiqueta UTM de los leads de la web y GA4 por grupo de canal.

- gads_factura: facturas del proveedor de Google Ads (make gads-cargar). Solo añadir: recargar un mes lo sustituye en
  gads_factura_vigente (para cada mes, solo las filas de la última carga que lo trae).
- walcu_web_etiqueta_semana: leads de la web por semana, tipo y etiqueta UTM (make walcu-etiqueta-cargar), solo
  recuentos. Solo añadir; walcu_web_etiqueta_semana_vigente da, para cada semana, su última carga. Sirve para el
  REPARTO por etiqueta, nunca para los totales (esos son los de walcu_campana_semana).
- ga4_canal_semana y ga4_gads_campana_semana: sesiones, interacción y eventos de lead por semana, tipo y grupo de canal
  (config/ga4_intencion.yaml, grupos_ga4) y, del grupo google_ads, por campaña. Van con la misma carga que
  ga4_intencion_semana: ga4_intencion_carga.con_grupos dice si la carga de la semana las trae.
- panel_gads_mes y panel_gads_etiqueta (contrato del panel): las rehace ingesta/gads.py.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-01
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def _solo_anadir(tabla: str) -> str:
    return (f"CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON {tabla} FOR EACH ROW EXECUTE FUNCTION cdf_solo_anadir();\n"
            f"CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON {tabla} FOR EACH STATEMENT EXECUTE FUNCTION cdf_solo_anadir();\n")


ETIQUETAS = "CHECK (etiqueta IN ('google_ads', 'meta', 'sin_etiqueta', 'otros'))"
RECUENTOS = "\n".join(f"    {c} integer NOT NULL CHECK ({c} >= 0)," for c in ("leads", "citas", "ventas", "num_inexistente"))
GA4 = "\n".join(f"    {c} bigint NOT NULL DEFAULT 0 CHECK ({c} >= 0)," for c in (
    "sesiones", "sesiones_interaccion", "lead_nuevos", "lead_segunda_mano", "solicitar_informacion",
    "click_llamada_email"))

UPGRADE = f"""
CREATE TABLE gads_factura (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fecha_carga    timestamptz   NOT NULL,
    run_id         text          NOT NULL,
    fichero_origen text          NOT NULL,               -- solo el nombre del fichero, sin la ruta
    huella_fichero text          NOT NULL,
    fecha_factura  date          NOT NULL,
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO')),
    importe        numeric(12,2) NOT NULL CHECK (importe >= 0),     -- euros, sin IVA
    campana        text          NOT NULL
);
CREATE INDEX gads_factura_fecha ON gads_factura (fecha_factura, fecha_carga DESC, id DESC);
{_solo_anadir("gads_factura")}
CREATE VIEW gads_factura_vigente AS
    SELECT f.*, u.mes FROM gads_factura f
    JOIN (SELECT DISTINCT ON (date_trunc('month', fecha_factura)) date_trunc('month', fecha_factura)::date AS mes, run_id
          FROM gads_factura ORDER BY date_trunc('month', fecha_factura), fecha_carga DESC, id DESC) u
      ON u.mes = date_trunc('month', f.fecha_factura)::date AND u.run_id = f.run_id;

CREATE TABLE walcu_web_etiqueta_semana (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fecha_carga    timestamptz   NOT NULL,
    run_id         text          NOT NULL,
    fichero_origen text          NOT NULL,
    huella_fichero text          NOT NULL,
    semana         date          NOT NULL CHECK (extract(isodow FROM semana) = 1),
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO')),
    etiqueta       text          NOT NULL {ETIQUETAS},
{RECUENTOS}
    UNIQUE (run_id, semana, tipo, etiqueta)
);
CREATE INDEX walcu_web_etiqueta_semana_semana ON walcu_web_etiqueta_semana (semana, fecha_carga DESC, id DESC);
{_solo_anadir("walcu_web_etiqueta_semana")}
CREATE VIEW walcu_web_etiqueta_semana_vigente AS
    SELECT w.* FROM walcu_web_etiqueta_semana w
    JOIN (SELECT DISTINCT ON (semana) semana, run_id FROM walcu_web_etiqueta_semana
          ORDER BY semana, fecha_carga DESC, id DESC) u
      ON u.semana = w.semana AND u.run_id = w.run_id;

ALTER TABLE ga4_intencion_carga ADD COLUMN con_grupos boolean NOT NULL DEFAULT false;
CREATE OR REPLACE VIEW ga4_intencion_carga_vigente AS
    SELECT DISTINCT ON (semana) * FROM ga4_intencion_carga ORDER BY semana, cargado_at DESC, id DESC;
CREATE TABLE ga4_canal_semana (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         text          NOT NULL,
    semana         date          NOT NULL,
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO', 'sin_tipo')),
    canal          text          NOT NULL,
{GA4}
    tiempo_interaccion double precision NOT NULL DEFAULT 0 CHECK (tiempo_interaccion >= 0),    -- segundos
    FOREIGN KEY (run_id, semana) REFERENCES ga4_intencion_carga (run_id, semana),
    UNIQUE (run_id, semana, tipo, canal)
);
{_solo_anadir("ga4_canal_semana")}
CREATE TABLE ga4_gads_campana_semana (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         text          NOT NULL,
    semana         date          NOT NULL,
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO', 'sin_tipo')),
    campana        text          NOT NULL,
{GA4}
    tiempo_interaccion double precision NOT NULL DEFAULT 0 CHECK (tiempo_interaccion >= 0),
    FOREIGN KEY (run_id, semana) REFERENCES ga4_intencion_carga (run_id, semana),
    UNIQUE (run_id, semana, tipo, campana)
);
{_solo_anadir("ga4_gads_campana_semana")}
CREATE VIEW ga4_canal_semana_vigente AS
    SELECT s.* FROM ga4_canal_semana s
    JOIN ga4_intencion_carga_vigente c ON c.semana = s.semana AND c.run_id = s.run_id;
CREATE VIEW ga4_gads_campana_semana_vigente AS
    SELECT s.* FROM ga4_gads_campana_semana s
    JOIN ga4_intencion_carga_vigente c ON c.semana = s.semana AND c.run_id = s.run_id;

CREATE TABLE panel_gads_mes (
    dia              date        NOT NULL,
    origen           text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at     timestamptz NOT NULL DEFAULT now(),
    mes              date        NOT NULL CHECK (extract(day FROM mes) = 1),
    tipo             text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    inversion_cents  bigint      NOT NULL CHECK (inversion_cents >= 0),
    -- 'gasto_real': sitio para la exportación del proveedor o la cuenta vinculada a GA4; mandará sobre las facturas
    fuente_inversion text        NOT NULL CHECK (fuente_inversion IN ('facturas', 'gasto_real')),
{RECUENTOS}
    citas_completas  boolean     NOT NULL,
    ventas_completas boolean     NOT NULL,
    madura           boolean     NOT NULL,               -- cuenta para la referencia del año
    PRIMARY KEY (origen, dia, mes, tipo)
);
CREATE TABLE panel_gads_etiqueta (
    dia              date        NOT NULL,
    origen           text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at     timestamptz NOT NULL DEFAULT now(),
    trimestre        date        NOT NULL CHECK (extract(day FROM trimestre) = 1),
    tipo             text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    etiqueta         text        NOT NULL {ETIQUETAS},
{RECUENTOS}
    citas_completas  boolean     NOT NULL,
    PRIMARY KEY (origen, dia, trimestre, tipo, etiqueta)
);
GRANT SELECT ON panel_gads_mes, panel_gads_etiqueta TO cdf_panel;
"""

DOWNGRADE = """
DROP TABLE IF EXISTS panel_gads_etiqueta;
DROP TABLE IF EXISTS panel_gads_mes;
DROP VIEW IF EXISTS ga4_gads_campana_semana_vigente;
DROP VIEW IF EXISTS ga4_canal_semana_vigente;
DROP TABLE IF EXISTS ga4_gads_campana_semana;
DROP TABLE IF EXISTS ga4_canal_semana;
DROP VIEW IF EXISTS ga4_fichas_modelo_semana_vigente;
DROP VIEW IF EXISTS ga4_intencion_semana_vigente;
DROP VIEW IF EXISTS ga4_intencion_carga_vigente;
ALTER TABLE ga4_intencion_carga DROP COLUMN con_grupos;
CREATE VIEW ga4_intencion_carga_vigente AS
    SELECT DISTINCT ON (semana) * FROM ga4_intencion_carga ORDER BY semana, cargado_at DESC, id DESC;
CREATE VIEW ga4_intencion_semana_vigente AS
    SELECT s.* FROM ga4_intencion_semana s
    JOIN ga4_intencion_carga_vigente c ON c.semana = s.semana AND c.run_id = s.run_id;
CREATE VIEW ga4_fichas_modelo_semana_vigente AS
    SELECT f.* FROM ga4_fichas_modelo_semana f
    JOIN ga4_intencion_carga_vigente c ON c.semana = f.semana AND c.run_id = f.run_id;
DROP VIEW IF EXISTS walcu_web_etiqueta_semana_vigente;
DROP TABLE IF EXISTS walcu_web_etiqueta_semana;
DROP VIEW IF EXISTS gads_factura_vigente;
DROP TABLE IF EXISTS gads_factura;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
