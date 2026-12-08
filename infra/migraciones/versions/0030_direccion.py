"""Nueva vista de Dirección: parámetros de negocio con historial, meses por canal, vendedores y días de stock.

- direccion_parametro: objetivo de ventas, presupuesto, margen, coste por cita y coste fijo por tipo, editables desde
  Dirección. Solo añadir: cada cambio es una fila (quién, cuándo y desde qué mes vale). Los valores iniciales salen de
  config/direccion.yaml, no de aquí.
- walcu_vendedor_semana: negociaciones abiertas y vendidas por semana, vendedor y tipo (make walcu-vendedores-cargar);
  walcu_vendedor_semana_vigente da, para cada semana, su última carga.
- panel_direccion_mes (contrato): gasto, leads, negociaciones abiertas y ventas cerradas por mes, canal y tipo, por
  fechas como la comparación anual (ingesta/direccion.py).
- panel_vendedor_mes (contrato): lo mismo por vendedor y mes.
- panel_mercado_modelo: mediana de días de nuestros anuncios y días de los anuncios de otros que salen (rotación de la
  competencia); panel_modelo: la mediana de días de los nuestros.
- alertas_salida: también los mensajes de Telegram de Dirección: resumen semanal ('resumen'), cierre de mes ('cierre'),
  avisos puntuales ('aviso_direccion', con el indicador en `alertas`) y respuestas a /resumen ('comando').
- direccion_indicador_estado: cada día, si cada indicador de «Hoy hay que decidir» está en rojo o no (para avisar solo
  cuando pasa a rojo). Solo añadir; una fila por día e indicador.
- telegram_actualizacion: las actualizaciones de Telegram ya leídas (getUpdates), para no leerlas dos veces. Sin
  textos, ni chats, ni personas: el número, si era /resumen y si venía del chat de Dirección. Solo añadir.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-08
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

PARAMETROS = "'objetivo_ventas', 'presupuesto', 'margen', 'coste_cita', 'coste_fijo'"

UPGRADE = f"""
CREATE TABLE direccion_parametro (
    id            bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo          text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    parametro     text        NOT NULL CHECK (parametro IN ({PARAMETROS})),
    valor         numeric     NOT NULL CHECK (valor >= 0),         -- coches o euros al mes, según el parámetro
    desde         date        NOT NULL CHECK (extract(day FROM desde) = 1),   -- mes desde el que vale
    usuario       text        NOT NULL,                            -- usuario del panel que lo cambia
    cambiado_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX direccion_parametro_vigente ON direccion_parametro (tipo, parametro, desde, cambiado_at DESC, id DESC);
CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON direccion_parametro FOR EACH ROW
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON direccion_parametro FOR EACH STATEMENT
    EXECUTE FUNCTION cdf_solo_anadir();

CREATE TABLE walcu_vendedor_semana (
    id             bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fecha_carga    timestamptz   NOT NULL,
    run_id         text          NOT NULL,
    fichero_origen text          NOT NULL,
    huella_fichero text          NOT NULL,
    semana         date          NOT NULL CHECK (extract(isodow FROM semana) = 1),
    vendedor       text          NOT NULL,
    tipo           text          NOT NULL CHECK (tipo IN ('VN', 'VO')),
    negociaciones  integer       NOT NULL CHECK (negociaciones >= 0),   -- abiertas en la semana
    vendidas       integer       NOT NULL CHECK (vendidas >= 0),        -- cerradas como vendidas en la semana
    UNIQUE (run_id, semana, vendedor, tipo)
);
CREATE INDEX walcu_vendedor_semana_semana ON walcu_vendedor_semana (semana, fecha_carga DESC, id DESC);
CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON walcu_vendedor_semana FOR EACH ROW
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON walcu_vendedor_semana FOR EACH STATEMENT
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE VIEW walcu_vendedor_semana_vigente AS
    SELECT w.* FROM walcu_vendedor_semana w
    JOIN (SELECT DISTINCT ON (semana) semana, run_id FROM walcu_vendedor_semana
          ORDER BY semana, fecha_carga DESC, id DESC) u
      ON u.semana = w.semana AND u.run_id = w.run_id;

CREATE TABLE panel_direccion_mes (
    dia                   date        NOT NULL,           -- corte: último día con datos de Meta y de Walcu
    origen                text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at          timestamptz NOT NULL DEFAULT now(),
    mes                   date        NOT NULL CHECK (extract(day FROM mes) = 1),
    periodo               text        NOT NULL CHECK (periodo IN ('mes', 'hasta_dia')),   -- hasta_dia: hasta el
                                                          -- mismo día del mes del corte, un año antes
    hasta                 date        NOT NULL,
    canal                 text        NOT NULL CHECK (canal IN ('meta', 'google_ads', 'otros')),
    tipo                  text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    -- NULL: sin datos de esa fuente en el mes (no es 0)
    gasto_cents           bigint      CHECK (gasto_cents >= 0),
    fuente_gasto          text        CHECK (fuente_gasto IN ('api', 'facturas', 'gasto_real')),
    leads                 integer     CHECK (leads >= 0),
    negociaciones         integer     CHECK (negociaciones >= 0),
    ventas                integer     CHECK (ventas >= 0),
    semanas               integer     NOT NULL CHECK (semanas >= 0),
    semanas_walcu         integer     NOT NULL CHECK (semanas_walcu >= 0),
    semanas_negociaciones integer     NOT NULL CHECK (semanas_negociaciones >= 0),
    PRIMARY KEY (origen, dia, mes, periodo, canal, tipo)
);
CREATE TABLE panel_vendedor_mes (
    dia            date        NOT NULL,
    origen         text        NOT NULL CHECK (origen IN ('real', 'ejemplo')),
    calculado_at   timestamptz NOT NULL DEFAULT now(),
    mes            date        NOT NULL CHECK (extract(day FROM mes) = 1),
    vendedor       text        NOT NULL,
    tipo           text        NOT NULL CHECK (tipo IN ('VN', 'VO')),
    negociaciones  integer     NOT NULL CHECK (negociaciones >= 0),
    vendidas       integer     NOT NULL CHECK (vendidas >= 0),
    PRIMARY KEY (origen, dia, mes, vendedor, tipo)
);

ALTER TABLE panel_mercado_modelo
    ADD COLUMN dias_mediana_propios integer,              -- mediana de días publicados de nuestros anuncios
    ADD COLUMN dias_cota_propios    boolean,
    ADD COLUMN salidas_7_otros      integer,              -- anuncios de otros que dejan de verse en 7 días
    ADD COLUMN dias_salida_otros    numeric;              -- y sus días publicados de media (rotación)
ALTER TABLE panel_modelo
    ADD COLUMN dias_propio          integer CHECK (dias_propio >= 0),
    ADD COLUMN dias_propio_cota     boolean;

ALTER TABLE alertas_salida DROP CONSTRAINT alertas_salida_que_check;
ALTER TABLE alertas_salida ADD CONSTRAINT alertas_salida_que_check
    CHECK (que IN ('alertas', 'accion', 'resumen', 'cierre', 'aviso_direccion', 'comando'));

CREATE TABLE direccion_indicador_estado (
    fecha         date NOT NULL,
    indicador     text NOT NULL,                       -- gasto:VN, ventas:VO, canal:meta:VO, stock_vo:VO…
    estado        text NOT NULL CHECK (estado IN ('rojo', 'normal')),
    registrado_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (fecha, indicador)
);
CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON direccion_indicador_estado FOR EACH ROW
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON direccion_indicador_estado FOR EACH STATEMENT
    EXECUTE FUNCTION cdf_solo_anadir();

CREATE TABLE telegram_actualizacion (
    update_id          bigint PRIMARY KEY,
    comando            text CHECK (comando IN ('resumen')),
    en_chat_direccion  boolean NOT NULL,
    leido_at           timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER solo_anadir BEFORE UPDATE OR DELETE ON telegram_actualizacion FOR EACH ROW
    EXECUTE FUNCTION cdf_solo_anadir();
CREATE TRIGGER sin_truncate BEFORE TRUNCATE ON telegram_actualizacion FOR EACH STATEMENT
    EXECUTE FUNCTION cdf_solo_anadir();

GRANT SELECT, INSERT ON direccion_parametro TO cdf_panel;
GRANT SELECT ON panel_direccion_mes, panel_vendedor_mes TO cdf_panel;
"""

DOWNGRADE = """
DROP TABLE IF EXISTS telegram_actualizacion;
DROP TABLE IF EXISTS direccion_indicador_estado;
DELETE FROM alertas_salida WHERE que IN ('resumen', 'cierre', 'aviso_direccion', 'comando');
ALTER TABLE alertas_salida DROP CONSTRAINT alertas_salida_que_check;
ALTER TABLE alertas_salida ADD CONSTRAINT alertas_salida_que_check CHECK (que IN ('alertas', 'accion'));
ALTER TABLE panel_modelo DROP COLUMN IF EXISTS dias_propio, DROP COLUMN IF EXISTS dias_propio_cota;
ALTER TABLE panel_mercado_modelo DROP COLUMN IF EXISTS dias_mediana_propios, DROP COLUMN IF EXISTS dias_cota_propios,
    DROP COLUMN IF EXISTS salidas_7_otros, DROP COLUMN IF EXISTS dias_salida_otros;
DROP TABLE IF EXISTS panel_vendedor_mes;
DROP TABLE IF EXISTS panel_direccion_mes;
DROP VIEW IF EXISTS walcu_vendedor_semana_vigente;
DROP TABLE IF EXISTS walcu_vendedor_semana;
DROP TABLE IF EXISTS direccion_parametro;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
