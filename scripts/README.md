# scripts

Herramientas que se ejecutan en el Mac, no en el servidor.

## walcu_agregar.py

Agrega la exportación de leads de Walcu (`.xlsx` o `.csv`, tal como la saca el CRM) por semana (el lunes
de la semana ISO de la fecha del lead), origen, campaña y tipo, y escribe el CSV que carga
`make walcu-cargar` en el servidor. Las citas y las ventas de un lead cuentan en la semana del lead
(cohorte), aunque lleguen después: reexportar y recargar semanas ya cargadas las actualiza.

    make walcu-agregar ENTRADA=~/Descargas/leads.xlsx SALIDA=~/Descargas/walcu_semanal.csv
    scp -i ~/.ssh/cdf_hetzner ~/Descargas/walcu_semanal.csv cdf@<ip>:/opt/cdf/entrada/
    # en el servidor
    make walcu-cargar FICHERO=/opt/cdf/entrada/walcu_semanal.csv

- Lee solo las columnas de `config/walcu_export.yaml` (Origen, Detalle campaña, Tipo de vehículo
  solicitado, Fecha Lead, Id negociación creada, Resultado última actividad, Estado, Motivo fracaso,
  Código postal, Sede, Equipo y, solo si hay comerciales excluidos o consultas generales, Vendedor y Llamante); las demás no se leen. Código
  postal, Sede, Equipo, Vendedor y Llamante no se escriben nunca. El `.xlsx` se lee
  con la biblioteca estándar, sin dependencias nuevas.
- **Etiquetas de la web**: escribe además `<salida>_web_etiqueta.csv` (leads de la web por semana, tipo y etiqueta UTM)
  para `make walcu-etiqueta-cargar`, con las reglas de `etiquetas_web`. Lee UTM Source, UTM Medium y UTM Campaign, que no
  se escriben; si la exportación no las trae, no se genera.
- **Comerciales excluidos**: fichero local opcional, por defecto `~/cdf_walcu/comerciales_excluidos.txt`
  (otro con `EXCLUIDOS=…` o `--excluidos`), un nombre por línea (sin mayúsculas ni tildes; `#` comenta). Sus
  leads se descartan antes de agregar. Lleva nombres: **no se versiona** (`.gitignore`), no se copia al
  repositorio ni al servidor, y el registro solo dice cuántos leads se han excluido. Si el de por defecto no
  existe, no se excluye nada; si se indica uno que no existe, no se escribe nada.
- Cita: el lead tiene negociación creada, por su campo o, con `NEGOCIACIONES=…`, porque la exportación de
  negociaciones lo enlaza («ID Origen Lead»); varias negociaciones, una cita. Con `cita_excluye_presupuesto_telefono:
  true` (`config/concesionario.yaml`), salvo que su «Resultado última actividad» esté en `actividades_no_cita`. Venta:
  cita con un estado de `estados_venta` o una negociación cerrada como vendida. Si ninguna negociación casa con un
  lead, no se escribe nada. Con `VENTAS=…` escribe también el CSV de ventas por fecha. Número
  inexistente: el motivo de fracaso contiene uno de `motivos_num_inexistente`. Venta: el Estado contiene
  «Vendido»; número inexistente: «Número inexistente» (valores reales de la exportación).
- **Tipo VN/VO**, por este orden: 1. el nombre de la campaña (`[VN]`/`[VO]`; VN o VO al principio; una de
  `palabras_vo` —«ocasión», «boutique», «seminuevo»— → VO); 2. si no lo dice, sede o equipo del lead en
  `sedes_vo` / `equipos_vo` (Carpa VO, VO) → VO; 3. «Tipo de vehículo solicitado» por `tipos` («VO» y «Km0» →
  VO); 4. `tipo_por_defecto` (VN). Walcu marca «Nuevo» casi todos los leads de campañas de ocasión, así que el
  campo va detrás. El registro dice cuántos leads salen de cada paso.
- **Empresas del grupo con su propio marketing** (`propio.empresas_excluidas` de `config/concesionario.yaml`,
  hoy Covey): los leads cuya sede, equipo u origen contienen ese texto se descartan; se cuentan y se avisa.
- **Consultas generales** (`propio.consultas_generales`): fuera el lead con la misma persona de la lista en «Llamante» y en
  «Vendedor», en cualquier orden de nombre y apellidos. «Llamante» solo se lee si hay lista; nunca se escribe.
- **Sedes excluidas** (`propio.sedes_excluidas`): fuera el lead cuya sede contiene uno de esos textos (nunca por la web
  de origen), salvo que tenga una negociación de un coche de la marca en otra sede (hace falta `NEGOCIACIONES=`).
- **Negociaciones**: cuenta toda negociación de un coche de la marca, sea cual sea la sede (otra marca del grupo, otra
  sede propia o una sede excluida): solo quedan fuera las de `empresas_excluidas` (por sede, equipo u origen) y los
  coches de otras marcas (`propio.ventas_marcas_excluidas`, por tipo: por la marca, «Marca» si la exportación la trae,
  o el modelo). Lo mismo para la cita y la venta de los leads, las ventas y las negociaciones por fecha.
- **Negociaciones por semana** (`NEGOCIACIONES_SEMANA=…`, con `NEGOCIACIONES=`): de la exportación de negociaciones,
  cuántas se abrieron cada semana («Fecha Negociación») y cuántas vendidas se cerraron («Fecha de cierre»), por origen
  («Origen Negociación», agrupado como los leads), tipo y modelo, para `make walcu-negociaciones-cargar`. Con las
  mismas exclusiones que las ventas; el registro cuenta lo que quita cada una. Sin esas dos columnas, no escribe nada.
- **Canal** (lo atribuye el servidor por el origen): Meta, el origen Facebook; Google Ads, cualquier web del grupo
  (`google_ads.origenes` y `patrones` de `config/concesionario.yaml`), que se escribe tal cual, en minúsculas, y el origen
  «Google Ads»; el resto, otros. El registro dice cuántos leads y negociaciones van a cada canal.
- **Recuperación** (`recuperacion` de `config/walcu_export.yaml`): el lead cuenta por el canal por el que entró el cliente
  la primera vez: toma origen y campaña de su primer lead anterior con el mismo «ID de Registro» que no sea de
  Recuperación. El identificador se seudonimiza al leerlo (HMAC con una sal aleatoria de cada ejecución) y nunca se
  escribe ni se muestra. Sin lead anterior, se queda en Recuperación. Las negociaciones de Recuperación toman el canal
  de su lead («ID Origen Lead»), si se agrega a la vez la exportación de leads.
- **Otras marcas**: los leads de campañas de otras marcas del grupo se descartan, se cuentan y se avisa.
  Listas en `config/concesionario.yaml`: `propio.prefijos_excluidos` (primera palabra seguida de su etiqueta
  entre corchetes: «AU [VN] …») y `propio.palabras_excluidas` (palabra entera en cualquier posición: «EXT SK
  …», «… 2025-SK», «3-dias-de-ocasion-audi»; también PV, posventa: «VW [PV] [2025] …»).
- Zona por el código postal con la zona cercana de `config/concesionario.yaml` (nada de provincias en el
  código). El código postal no se escribe nunca.
- Orígenes: los de `config/walcu_export.yaml` y la web propia (`propio.web` de
  `config/concesionario.yaml`); los demás, «otros».
- Nada personal ni en el CSV ni en lo que muestra: solo recuentos, y los valores de Estado, Tipo y los
  motivos de fracaso que se repiten (al menos 5 veces), para ajustar la configuración. Antes de escribir, el
  CSV pasa la misma validación que en el servidor (`ingesta/walcu.py`).

- **Vendedores** (`VENDEDORES=…`, `--vendedores`): negociaciones abiertas (por semana de apertura) y vendidas (por
  semana de cierre) de cada vendedor y tipo, con las mismas exclusiones que el resto, para
  `make walcu-vendedores-cargar`. Es el único CSV con el nombre del vendedor (personal del concesionario, no un
  cliente); sin vendedor en Walcu, «(sin vendedor)».

Los estados, tipos y motivos son texto que configura cada concesionario en Walcu: la primera vez,
comprobar con lo que escribe el script y ajustar `config/walcu_export.yaml`.

## Cómo se prueba

`tests/test_walcu_meta_hist.py` (una exportación sintética en `.csv` y en `.xlsx` con columnas personales
que no deben aparecer en la salida ni en el registro):

    .venv/bin/python -m pytest tests/test_walcu_meta_hist.py
