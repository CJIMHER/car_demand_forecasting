# Hito 1b · Nueva vista de Dirección (decidir, estadísticas, stock, predicción y vendedores)

Rama `hito-1b-direccion-2` desde `origin/main` (`05ec34b`, con hito-1b-canales-pestanas). Sin push y sin conectarse al
servidor.

## 1. Parámetros de negocio

- Valores de partida por tipo en `config/direccion.yaml` (8 / 5 coches, 5.000 / 2.500 €, 3.300 / 1.545 €, 15 €,
  1.483 / 740 €). Nada de eso en el código ni en la migración.
- `direccion_parametro` (migración 0030), solo añadir: cada cambio es una fila con usuario, momento y el mes desde el que
  vale. El valor de un mes es el del último cambio que vale desde ese mes o antes; sin cambios, el de partida.
- Formulario en Dirección → Estadísticas («Objetivos, presupuesto y márgenes»), solo para dirección y técnico
  (`POST /direccion/parametros`, con CSRF). Admite «5.000», «1483,50» o «15 €»; rechaza lo que no sea un número ≥ 0 y no
  guarda nada. Solo anota lo que cambia. Debajo, los últimos cambios.

## 2. Las cuatro pestañas

`/direccion?pestana=decidir|estadisticas|stock|prediccion`: el HTML lleva las cuatro y solo la activa está a la vista
(funciona sin JavaScript; el selector de tipo conserva la pestaña). Los bloques que ya había siguen, repartidos:

- **Hoy hay que decidir**: los avisos, las tarjetas de arriba y las alertas de hoy.
- **Estadísticas**: la tabla nueva, vendedores, coste por venta por fechas, Meta, referencias, Google Ads, tráfico,
  ventas o salidas por mes y el formulario.
- **Stock**: stock por modelo, días en exposición, mercado y precio de nuestros VO.
- **Predicción**: la previsión nueva, las ventas acumuladas, la previsión de Meta y la campaña general.

Cálculos en `analitica/direccion.py` (los mismos que el resumen de Telegram); vista en `panel/direccion_pestanas.py`;
textos en `config/mensajes_direccion.yaml`. Las cifras de retorno, ventas y gasto llevan a su detalle en Marketing o en
Ventas.

### Hoy hay que decidir

Como mucho tres avisos, de más a menos euros en juego:

| Aviso | Cuándo | Euros en juego | Lo lleva |
| --- | --- | --- | --- |
| Gasto | gasto del año (meses cerrados) más de un 10 % por encima del presupuesto acumulado | el exceso | dirección |
| Ventas | previsión del mes con menos de un 50 % de llegar, o 3 últimos meses por debajo del 80 % del objetivo | ventas que faltan × margen | ventas |
| Canal | retorno de los 3 últimos meses por debajo del 50 % (revisar) o de 0 (pararlo o rehacerlo), con al menos 500 € | lo que falta para el 50 % | marketing |
| Google Ads sin citas | último mes cerrado con inversión y ninguna cita | lo invertido | marketing |
| Stock de VO | coches con más de 90 días | — | ventas |
| Motor | alertas abiertas de las reglas que lista la configuración | — (detrás, por prioridad) | según la regla |

### Estadísticas

Del mes en curso, de los 3 últimos meses cerrados y del año (enero al último mes cerrado), frente a los mismos meses del
año anterior: retorno total y por canal, coste por venta de anuncios y completo (ámbar desde el 80 % del margen, rojo
por encima), margen, coste por cita, ventas frente al objetivo, gasto frente al presupuesto y días hasta vender o
retirar nuestros coches (`panel_salidas_stock`). Debajo, la rotación de la competencia con su fecha.

### Stock

Por modelo, VN y VO: unidades, mediana de días (de nuestros anuncios: columnas nuevas de `panel_mercado_modelo` y
`panel_modelo`), precio frente a la competencia y cobertura; ordenado por días. En VO, al pulsar un modelo, sus coches
uno a uno (el bloque de precio de nuestros VO). La fecha de nuestro stock y la de la competencia, a la vista.

### Predicción

Por tipo, el mes en curso y el siguiente: leads, citas y ventas con su banda del 80 %, la probabilidad de llegar al
objetivo y, si no se llega, lo que habría que invertir de más (ventas que faltan × coste por venta del canal de mejor
retorno de los 3 últimos meses), con el aviso de que más inversión no siempre rinde igual y sin pasar del doble del
presupuesto.

## 3. Vendedores

`make walcu-agregar … VENDEDORES=…` escribe `walcu_vendedor_semana` (negociaciones por semana de apertura y vendidas
por semana de cierre, con las mismas exclusiones); `make walcu-vendedores-cargar`; `panel_vendedor_mes`. En
Estadísticas, solo para dirección y técnico: citas por venta de cada vendedor, 3 últimos meses y año, frente a la media
del equipo (total de citas ÷ total de ventas).

## 4. Resumen de los lunes

`alertas/resumen_direccion.py`, después del motor de alertas de las 09:15 (`infra/jobs/tarea.sh alertas`); solo los
lunes y una vez por día. Cabecera, los avisos (como mucho tres) y una línea por tipo con ventas del mes frente al
objetivo, previsión de fin de mes, gasto del año frente al presupuesto y retorno de los 3 últimos meses: 6 líneas (como
mucho 10). Queda en `alertas_salida`.

## Comprobado

- Con la tabla de validación del encargo, el ROI sale exacto: VN Meta 379 %, Google Ads 151 %, total 178 %; VO Meta
  18 %, Google Ads 148 %, total 31 % (`test_roi_con_la_tabla_de_validacion`).
- Con los CSV del 06-12 de `~/cdf_walcu` cargados en una base de prueba (`test_con_los_ficheros_reales_de_2026`):
  - VN: 85 ventas de 88 en el año y 18 de 24 en los 3 últimos meses, como dice el encargo.
  - Google Ads según facturas: 41.500 € VN y 10.500 € VO.
  - Ventas y citas por canal, a unos puntos de la tabla: VN Meta 40 / 148 (41 / 152), VN Google Ads 33 / 118 (33 / 122),
    VO Meta 14 / 71 (14 / 75), VO Google Ads 18 / 49 (exacto).
  - Esos CSV no los he generado yo.
- Escenario del encargo (gasto VN un 23 % por encima, 18 de 24, Meta VO por debajo del 50 %): salen los tres avisos, en
  orden de euros.

## No comprobado

- El gasto diario de Meta de 2026 (no está en `~/cdf_walcu` por días): el ROI de Meta y el aviso de Meta VO con los
  datos reales, solo en el servidor.
- La exportación de negociaciones con «Vendedor»: el script no se ha ejecutado con la exportación real
  (`~/cdf_privado` está vacío).
- Los días de nuestro stock y la rotación de la competencia: hace falta `make precalcular DIA=2026-11-25` en el servidor.
- El panel con datos reales del servidor.

## Decisiones tomadas sin preguntar

- **Gasto frente al presupuesto: solo medios** (Meta + Google Ads), `gasto_frente_a_presupuesto: medios` en
  `config/direccion.yaml`. El encargo dice medios + citas + fijo, pero entonces VN iría un 60 % por encima (87.909 €
  frente a 55.000 €), no el 20-25 % que espera; con solo medios sale un 23 %. Con `completo` se usa la fórmula del
  encargo.
- **Periodos**: «año» es de enero al último mes cerrado y «3 meses», los 3 últimos cerrados, para que los bordes de
  facturas y días no muevan las cifras. El mes en curso cuenta hasta el corte, con el fijo y el presupuesto en
  proporción a sus días, y se compara con el mismo mes del año anterior hasta el mismo día. El objetivo del mes en curso,
  entero.
- **Ventas frente al objetivo**: todas las ventas cerradas (todos los canales); el retorno, solo Meta y Google Ads, como
  dice la fórmula.
- **Coste por cita medio** = medios ÷ citas de Meta y Google Ads (sin el coste de gestión por cita, que es un parámetro).
- **Inversión extra**: el coste por venta del canal elegido incluye las citas, no el fijo (más inversión no aumenta el
  fijo). El tope es el presupuesto del mes otra vez (el doble en total).
- **Previsión**: lo ya cerrado del mes más lo que falta. Meta con su posterior validada (la que ya hay) en las semanas
  que faltan; si no está validada, Meta, Google Ads y el resto con su media por semana de los 3 últimos meses (Poisson), y
  se dice. La previsión de Meta mide las ventas de los leads de esas semanas; se suma como si cerraran en el mes.
- **Avisos que el encargo daba por existentes**: «stock de VO de más de 90 días» y «Google Ads sin citas» no existían en
  el motor; los calcula `analitica/direccion.py` con su regla en la configuración. Los del motor que salen, con su
  prioridad y responsable, también están en la configuración (por el id de la regla).
- **Euros en juego** de cada aviso: tabla de arriba. Los avisos sin euros van detrás, por prioridad.
- **Rotación**: nuestra, la media de días publicados de los coches que salen en el periodo (`panel_salidas_stock`, la
  estimación de ventas mientras no llega el CRM); de la competencia, la media de días de los anuncios de otros de la
  provincia que dejan de verse en 7 días, del último día con datos.
- **Días en stock por modelo**: los de nuestros anuncios publicados (hasta que llegue la API de Walcu), «≥» si alguno
  ya estaba el primer día.
- **El nombre del vendedor** se guarda (`walcu_vendedor_semana`): es personal del concesionario, no un cliente, y el
  bloque lo necesita. Solo lo ven dirección y técnico. Ni teléfonos ni correos (la carga los rechaza).
- **Cargar facturas de Google Ads** rehace ahora todas las referencias (antes, solo Google Ads), para que Dirección y la
  comparación anual no esperen al día siguiente.
- **Resumen de los lunes** en la misma tarea de las 09:15, después del motor, para llevar los avisos del día.

## Cómo se prueba

    .venv/bin/python -m pytest tests/test_direccion.py

Puesta en marcha: `infra/deploy.md`, 7.25.
