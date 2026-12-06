# Hito 1b · Canales, sedes, reintentos de Meta y nueva organización del panel

Rama `hito-1b-canales-pestanas` desde `origin/main` (`8f41ea8`, con hito-1b-comparacion-anual). Sin push y sin
conectarse al servidor. Un commit por parte.

## A. Atribución por canal

- **Google Ads = todas las webs del grupo y «Google Ads»** (`google_ads.origenes` y `patrones` de
  `config/concesionario.yaml`). Los patrones cubren cualquier subdominio de grupoavisa.com (electricos.grupoavisa.com)
  y las variantes de websparksite-es.dealerk.com. Meta = Facebook (`origenes_meta`); el resto, otros (Carwow,
  Coches.net, AiVORA, Llamar, Contact Center, MARCA, Visita…). Un solo sitio decide: `Cruce.canal`, que usan el
  script, Google Ads y la comparación anual. El bloque de Google Ads dice «Webs del grupo».
- `make walcu-agregar` escribe las webs del grupo con su nombre, en minúsculas (antes caían en «otros»), para que el
  servidor las atribuya.
- **Recuperación**: se enlaza con el primer lead anterior del mismo cliente por «ID de Registro». El identificador se
  convierte al leerlo en un HMAC-SHA256 con una sal aleatoria de cada ejecución; el valor en claro no se guarda y la
  clave no sale en ningún fichero ni en el registro. El lead toma el origen y la campaña del original. Sin lead
  anterior, se queda en «Recuperación» (otros). Las negociaciones de Recuperación toman el origen de su lead por «ID
  Origen Lead».
- El registro dice los leads de cada canal, las recuperaciones enlazadas (y a qué canal) y las que no.

## B. Sedes

- **Negociaciones**: cuenta toda negociación de un coche de la marca, sea cual sea la sede. Solo quedan fuera Covey
  (`empresas_excluidas`, por sede, equipo u origen) y los coches de otras marcas (`ventas_marcas_excluidas`). Se quitan
  `negociaciones.sedes_excluidas` y `equipos_excluidos` y la exclusión por sede de otra marca de hito-1b-comparacion-anual.
  Vale para la cita y la venta de los leads, las ventas y las negociaciones por fecha.
- **Leads**: nunca por la web de origen (fuera `cartujamotor.com` de `sedes_excluidas`). Un lead con sede Cartuja Motor
  queda fuera, salvo que tenga una negociación de la marca en otra sede. Covey, consultas generales y comerciales
  excluidos, como antes. Los llamantes del equipo central no cambian nada.

## C. Meta

- **Reintentos**: 5xx, 429, o 400 con los códigos 1, 2, 4, 17 o 341, `is_transient` o «temporarily unavailable» (el
  error del domingo). Son 5 intentos con esperas de 1, 3, 7 y 15 minutos: unos 26 minutos en total.
- **Relleno**: cada descarga baja los últimos 7 días y, si una anterior falló, desde el primer día sin bajar (como
  mucho 31 días atrás).
- **Aviso**: si tras los reintentos sigue sin datos, el aviso de «Fuente caída» dice qué días faltan y cómo rellenarlos.
  Si otra descarga ya los bajó, no avisa.
- `make meta-descargar DESDE=… [HASTA=…]` rellena un periodo a mano.
- **Arreglado**: con un error pasajero sin `Retry-After`, la espera se recortaba a 5 minutos.

## D. Panel

- **Marketing**, tres subpestañas (`?pestana=meta|google_ads|tendencia`). El HTML lleva las tres y solo la activa está
  a la vista: funciona sin JavaScript, en escritorio y en móvil, y el selector de tipo conserva la subpestaña.
  - **Meta**: la comparación anual arriba y «Por mes del lead» abajo.
  - **Google Ads**: la comparación anual de Google Ads, su bloque, la calidad del clic por campaña (GA4, último
    trimestre cargado) y el tráfico por canal.
  - **Tendencia**: Google Trends, **Candidatos para las próximas campañas**, la recomendación por modelo y, en VO, el
    stock de ocasión.
- **Candidatos**: por modelo, VN y VO, tres señales (stock, precio frente a la competencia y tendencia) en verde,
  ámbar o rojo, con una frase. Umbrales en `config/candidatos.yaml`; frases en `config/mensajes_marketing.yaml`, sin
  umbrales. Primero los recomendados, por cobertura. Si el stock y los precios son viejos (pausa desde el 25-11), se dice
  con su fecha.
- **Ventas, Modelo a modelo** (VN y VO): oferta (nuestro stock, el del mercado, nuestro precio, el del mercado y la
  diferencia) y demanda (leads, negociaciones abiertas y ventas cerradas de 4 semanas y del año, y la tendencia). En VO,
  al pulsar un modelo, nuestros coches uno a uno con precio, frente al mercado, días y precio provisional.
- Tablas nuevas del contrato: `panel_modelo` (`ingesta/modelos.py`) y `panel_gads_campana`; migración 0029.

## Comprobado

- Los CSV `_v2` del 06-12 de `~/cdf_walcu` ya traen las webs del grupo con su nombre y «Recuperación» aparte.
  - Leads: www.grupoavisa.com 48 (como la referencia); las demás webs del grupo, 48 (la referencia dice 51);
    Recuperación 13 (la referencia, 16).
  - Facebook VN: 41 ventas cerradas en 2026 (la cifra de Cayetano).
  - Esos CSV no los he generado yo: sirven de referencia, no prueban este código.

## No comprobado

- **El script no se ha ejecutado con exportaciones reales**: `~/cdf_privado` está vacío. Falta confirmar:
  - que «ID de Registro» identifica al cliente, y no al lead;
  - las cifras de la tabla de referencia (51 / 20 / 7, 48 / 12 / 5, 16 / 12 / 4);
  - las de sedes (309 vendidas, 30 de Covey, 279 que cuentan; 32 en otras sedes).
- La API de Meta real: solo respuestas simuladas.
- El panel con datos reales del servidor.

## Decisiones tomadas sin preguntar

- **Recuperación** toma también la campaña del lead original, para que cuente en su campaña de Meta. La semana es la
  suya. Si su lead original es de otra marca, la exclusión de otras marcas lo quita.
- **Sin teléfono ni correo**: solo «ID de Registro», como dijiste. Sin esa columna, ninguna se enlaza y el registro lo
  avisa.
- **Las negociaciones de Recuperación** solo toman el canal del lead si se agrega a la vez la exportación de leads.
- **Covey** sigue excluido también por la web de origen; la regla «nunca por la web de origen» es para las sedes
  excluidas.
- **«Sede de Avisa»**: cualquier sede que no esté en `sedes_excluidas` (Cartuja Motor). Covey nunca cuenta. Sin la
  exportación de negociaciones no se sabe, y los leads de Cartuja Motor quedan fuera.
- **Reintentos y códigos de Meta**, en el código (`ingesta/meta.py`): son de la API, no del concesionario.
- **Precio**: nuestra mediana frente a la mediana del mercado de la provincia. Esa mediana incluye nuestros anuncios.
- **Tendencia**: búsquedas del propio modelo en su comparación de Google Trends; con varias comparaciones, la media.
  Un modelo que solo sale en Trends va en VN.
- **Datos que faltan**:
  - una señal sin datos sale gris y el modelo no se recomienda;
  - un modelo sin stock ni búsquedas no sale en los candidatos;
  - con stock y ninguna venta en 6 meses, el stock es verde.
- **«4 semanas»** son las 4 últimas ya terminadas, y la tendencia de la demanda compara las negociaciones abiertas con
  las 4 anteriores. Con menos de 3 en las dos, «pocos datos».
- **Dónde va cada bloque** (no lo decía el encargo):
  - la atención de Trends, ahora en los tres tipos;
  - la recomendación por modelo y el stock de ocasión, en Tendencia;
  - el tráfico por canal, en Google Ads;
  - las alertas, debajo de las tres subpestañas.

## Cómo se prueba

    .venv/bin/python -m pytest tests/test_canales_walcu.py tests/test_meta_reintentos.py tests/test_pestanas_modelos.py

Puesta en marcha: `infra/deploy.md`, 7.24.
