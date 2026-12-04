# Hito 1b · Comparación anual por fechas, tipo del gasto de Meta y exclusiones de Walcu

Rama `hito-1b-comparacion-anual` desde `origin/main` (`e7a53e7`, con hito-1b-citas-telefono). Sin push y sin conectarse
al servidor. Lleva también las exclusiones de la rama `hito-1b-exclusiones-walcu` (su commit, copiado), ampliadas.

## Qué se ha hecho

1. **Tipo del gasto de Meta por el nombre** (`Campanas.tipo_gasto`; `tipo_gasto.palabras` de `config/campanas.yaml`):
   [VN] o [VO] en cualquier sitio; si no, VN o VO al principio; si no, RENTING → VN. Todo el gasto de la campaña va a ese
   tipo, tenga o no leads en Walcu. Las que no lo dicen se reparten por sus leads de Walcu; sin leads, «sin asignar», que
   el panel enseña con su importe. Se usa en las referencias por año (`ingesta/referencias_meta.py`) y en la comparación
   anual.
2. **Negociaciones por semana** (`scripts/walcu_agregar.py --negociaciones-semana`, `ingesta/walcu_negociaciones.py`,
   migración 0028, `make walcu-negociaciones-cargar`): CSV `semana, fecha, origen, tipo, modelo, n` con las abiertas
   por semana de «Fecha Negociación» y las vendidas por semana de «Fecha de cierre», origen de «Origen Negociación»
   agrupado como los leads. Cada semana sustituye a la que hubiera.
3. **Comparación anual** (`ingesta/comparacion_anual.py` → `panel_comparacion_anual`; `panel/anual.py`): bloque
   «Comparación anual (por fechas)» en Marketing y tarjeta «Coste por venta por fechas» en Dirección. Las referencias
   por cohorte siguen, renombradas «Por mes del lead: qué dieron los leads de cada periodo».
4. **Exclusiones de Walcu**: consultas generales (misma persona en «Llamante» y «Vendedor»), sedes excluidas por sede u
   origen del lead y por sede, equipo u origen de la negociación, y sedes y coches de otras marcas fuera de ventas y
   negociaciones por fecha. El registro cuenta lo que quita cada una, en leads y en negociaciones (y cuántas vendidas).

## Comprobado

- **Clasificación con los ficheros de `~/cdf_walcu`**, al céntimo (la prueba admite el 1 %):

  | | VN | VO | Posventa (fuera) | Total sin posventa | Sin asignar |
  |---|---|---|---|---|---|
  | 2025 (`meta_campanas_2025.xlsx`) | 9.092,87 € | 6.670,35 € | 2.231,69 € | 15.763,22 € | 0 € |
  | 2026 (`meta_campanas_2026.csv`) | 25.986,41 € (1.742,48 € de renting) | 17.232,28 € | — | 43.218,69 € | 0 € |

- **Exclusiones**: el histórico `walcu_semanal_2026-12-01.csv` da 1.098 leads, 101 citas y 31 ventas de VN sumando la
  web (1.092 / 97 / 28) y el origen «Google Ads» (6 / 4 / 3), de la semana del 29-12-2025 a la del 23-11-2026.

## No comprobado (hace falta la exportación nueva)

- Las cifras de Cayetano (2026 hasta el 3 de diciembre): Meta VN, 41 ventas cerradas; Google Ads VN, 34; negociaciones
  con origen web abiertas en 2026 hasta el 1 de diciembre, 113 de VN y 35 de VO, con 29 y 9 vendidas.
- Los nombres de columna «Fecha Negociación», «Origen Negociación», «Llamante» y «Marca»: si faltan las dos primeras al
  pedir el CSV por semana, o las de consultas generales, el script no escribe nada; «Marca» es opcional.
- Nada contra el servidor: las cifras del panel con datos reales salen al cargar.

## Decisiones tomadas sin preguntar

- **Periodos**: el año anterior entero, el año anterior hasta el mismo día y el año en curso hasta el corte. Corte: el
  último día con datos de Meta y de Walcu a la vez (el menor). Los totales de un año entero no se comparan con los de
  uno a medias; los costes, sí.
- **Walcu llega por semanas**: una semana cuenta en el periodo si su jueves cae dentro. Por eso las negociaciones de los
  primeros y últimos días pueden diferir de un recuento por día exacto.
- **Campañas sin tipo en el nombre**: se reparten por sus leads de VN y VO de toda su vida, no solo del periodo. «Sin
  asignar» solo existe en Meta.
- **Google Ads**: las facturas de los meses del año hasta el mes del corte. Con facturas en el periodo pero ninguna de un
  tipo, ese tipo es 0 €; sin ninguna, «—».
- **Sin datos no es 0**: sin Meta, sin semanas de Walcu o sin negociaciones cargadas en el periodo, la cifra es «—», y el
  panel dice qué falta.
- **Canales**: Facebook (`origenes_meta`) es Meta; la web y «Google Ads» (`google_ads.origenes`), Google Ads. Carwow,
  Coches.net, AiVORA y «otros» no entran en ninguno. `web_etiquetada_meta_a_meta` no se aplica aquí (hoy está en false).
- **Exclusiones de las negociaciones**: valen para todas, abiertas y vendidas, y también miran el origen de la
  negociación (cartujamotor.com). Una con tipo desconocido no cuenta. Orden: comercial, empresa del grupo, sede excluida,
  sedes de `negociaciones.sedes_excluidas`, sede de otra marca, coche de otra marca.
- **`walcu_ventas` sigue igual**, del mismo agregado y con las mismas exclusiones: la comparación anual solo lee
  `walcu_negociaciones_semana`, así que no se duplican ventas.
- **Las referencias por año de VN y VO cambian** con el tipo por el nombre (más gasto con tipo). Son la «media» de las
  reglas c y d de Meta; los umbrales no se han tocado.
- **Asignaciones a mano** de `config/campanas.yaml` no deciden el tipo del gasto: solo el nombre y, si no, los leads.
- **Una semana que no aparece en un CSV nuevo de negociaciones** no se sustituye (como las etiquetas): con la exportación
  completa todas las semanas traen filas.
- **Datos de ejemplo** de la tabla nueva, como pide el contrato; sin el modo ejemplo no se ven.

## Cómo se prueba

    .venv/bin/python -m pytest tests/test_comparacion_anual.py tests/test_walcu_meta_hist.py tests/test_campana_general.py

Puesta en marcha: `infra/deploy.md`, 7.23.
