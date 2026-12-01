# Hito 1b · Google Ads en Marketing y GA4 por canal

Rama `hito-1b-google-ads` desde `origin/main` (`c967787`). Sin push y sin conectarse al servidor.

## Qué se ha hecho

1. **Facturas** (`make gads-cargar`, `ingesta/gads_facturas.py`, migración 0027): columnas cerradas, se rechaza entero lo
   que no vale y cada carga sustituye los meses que trae. La inversión va por mes de factura, sin repartir por
   semanas. El sitio del gasto real está preparado sin implementar: `gads.gasto_real` y `fuente_inversion`.
2. **Atribución** (`config/concesionario.yaml`, `google_ads`; `ingesta/gads.py`): la web y «Google Ads».
   `web_etiquetada_meta_a_meta`, por defecto false.
3. **Etiqueta UTM** (`walcu_web_etiqueta_semana`, `make walcu-etiqueta-cargar`): `scripts/walcu_agregar.py` escribe además
   `<salida>_web_etiqueta.csv`. Reglas en `config/walcu_export.yaml`. Solo para el reparto.
4. **Panel**: bloque «Google Ads» en Marketing (últimos 3 meses completos, referencia por año y de dónde vienen los leads
   de la web por trimestre) y tarjeta en Dirección. Sin alertas, sin Telegram y sin tocar la previsión.
5. **GA4**: grupos de canal (`grupos_ga4`), series semanales por grupo y por campaña de Google Ads, sección 7 de
   `make ga4-explorar`, `make gads-ga4-informe` y `make ga4-series-exportar`. Los canales antiguos se conservan.

## Comprobado con los ficheros de ~/cdf_walcu

Las cuatro filas de la tabla de referencias, los totales de facturas por año y el reparto por etiqueta salen iguales a
los del encargo (`test_referencias_y_reparto_con_los_ficheros_reales`; se salta donde no están los ficheros). Para los
leads se usa `walcu_semanal_historico.csv`. 32 facturas y 367 filas de etiquetas, válidas.

**`walcu_semanal_2026-11-29.csv` no pasa la validación de `make walcu-cargar`**: 7 filas de la web llevan en la campaña un
nombre con 9 o más dígitos seguidos, que la validación rechaza como posible teléfono. No se ha relajado. Ya está
corregido a mano y cargado: no hay que regenerarlo. Desde ahora `make walcu-agregar` escribe «(id de campaña de Meta)» cuando
la campaña es solo un número de 9 o más dígitos (identificador que llega por la UTM), sumando las filas que coinciden.

## No comprobado

Nada de GA4 se ha probado contra la API real: solo con respuestas simuladas. El informe se ha ejecutado con datos
sintéticos; sus resultados reales salen al lanzarlo en el servidor.

## Decisiones tomadas sin preguntar

- **Meses completos**: con todas sus semanas cargadas y terminadas, y no posteriores a la última factura cargada (de
  cualquier tipo). De después no se sabe la inversión y no se enseña como 0 €.
- **Maduración**: las 8 semanas se cuentan por semana, del domingo al día de carga de Walcu. «Provisional» usa los plazos
  que ya había (14 días las citas, 60 las ventas).
- **Sustituir un mes es sustituirlo entero**, VN y VO. Si el fichero nuevo no trae un tipo que había, avisa.
- **Nada se borra**: facturas y etiquetas son de solo añadir, con vistas `*_vigente`.
- **`web_etiquetada_meta_a_meta: true`**: se mueve la parte del total de Walcu que dice el reparto de la semana, redondeada.
  Entra en las referencias de Meta por año (también en la media de las reglas c y d), pero no en las campañas ni en la
  previsión.
- **La fuente manda sobre el medio** (decidido después): «facebook / cpc» es `meta` en las etiquetas UTM y en los grupos de
  GA4. El CSV histórico de etiquetas viene agregado con la regla que tuviera quien lo generó: no dice la fuente ni el
  medio. `make walcu-agregar` escribe cuántos leads tienen fuente de Meta y medio cpc o ppc.
- **Meta en GA4**: con fuente de Meta, también si GA4 la agrupa en Paid Search o Cross-network. Una visita de Facebook
  sin medio de pago sigue en `otros`. La fuente «META», con cualquier medio, es `meta` (pago etiquetado a mano).
- **Identificador de campaña**: también el número como lo guarda Excel («….0», «1.2E+17»). Un número con texto al lado
  sigue como «(campaña omitida)».
- **Sin columnas UTM** en la exportación no se escribe el CSV de etiquetas (todo saldría «sin etiqueta»).
- **«Con otra etiqueta»** tiene columna propia en el panel, para que cada trimestre sume (19 leads en total).
- **Otro concesionario** sin la sección `google_ads` no atribuye nada.
- **`google_ads` en GA4** incluye todo Paid Search (también Bing) y `meta`, todo Paid Social, como pide el encargo.
- **Dominio**: las series por grupo cuentan solo `dominios.propios`. Las antiguas también cuentan los compartidos y lo que
  llega sin dominio, así que no suman lo mismo.
- **Semanas cargadas antes de la 0027** no son ceros (`con_grupos`): hay que relanzar `make ga4-series`.
- **Informe**: mediana mínima de 20 sesiones para juzgar un apagado; un episodio exige 4 semanas limpias antes; campañas
  de menos de 30 sesiones por trimestre, juntas. Fijado en `config/google_ads.yaml` antes de ver los datos.
- **Punto 5**: además de las señales del 26-11, prueba las de los grupos nuevos. El informe dice cuántas se prueban.
- **Parcial «sin Meta ni Google Ads»**: quita el gasto de Meta y las sesiones de `google_ads` a la vez.
- **`advertiserAdCost`** se pide por campaña (la API lo exige) y sin filtro de dominio (toda la propiedad): puede ser coste importado, y se dice.
- **Exportación**: la columna `serie` lleva el tipo (`sesiones_VN`), porque las columnas son cerradas; los ceros no se
  escriben. Un nombre de campaña con aspecto de dato personal se guarda como «(campaña omitida)».
- **Datos de ejemplo**: las dos tablas nuevas los tienen, como pide el contrato; sin el modo ejemplo no se ven.

## Cómo se prueba

    .venv/bin/python -m pytest tests/test_google_ads.py tests/test_ga4_series.py tests/test_ga4_explorar.py

Puesta en marcha: `infra/deploy.md`, 7.21.
