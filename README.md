# wtsp_pita

Webhook mínimo con FastAPI para WhatsApp Cloud API (Meta Business).

**Flujo real (alto nivel)**
- Cliente envía WhatsApp → Meta dispara evento → tu webhook recibe JSON
- Tu backend decide respuesta → tu backend llama a Graph API → WhatsApp responde al cliente

## Requisitos
- Python 3.13 (el de Railway; fijado en `.python-version`). También probado en 3.11.

## Instalación
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Variables de entorno
Este proyecto lee variables desde el entorno. En desarrollo podés usar un archivo `.env`.

1) Copiá el ejemplo:
```bash
cp .env.example .env
```

2) Completá estas variables (nombres usados por el código):
- `WA_VERIFY_TOKEN`: lo elegís vos (una cadena secreta). Se carga en Meta al configurar el webhook y tiene que coincidir.
- `WA_ACCESS_TOKEN`: lo obtenés en Meta (token de acceso para Graph API) y sirve para enviar mensajes.
- `WA_PHONE_NUMBER_ID`: lo obtenés en la sección de WhatsApp Cloud API (Phone Number ID del número).
- `WA_GRAPH_VERSION`: opcional (por defecto `v22.0`).

Nota: el código también acepta `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` y `WHATSAPP_GRAPH_API_VERSION` por compatibilidad.

### Supabase (recomendado)
Este proyecto persiste leads, estado y mensajes en Supabase (Postgres) vía la API REST.

1) Crear un proyecto en Supabase

2) Crear las tablas
- Abrí Supabase Dashboard → SQL Editor
- Ejecutá el script: [supabase/schema.sql](supabase/schema.sql)

3) Configurar variables en Railway (o tu entorno)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` (solo backend; no exponer en frontend)

Opcional:
- `INGEST_API_KEY` (protege el endpoint `/prospectos/ingesta`)

## Ejecutar
```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

## Estructura del código
- `main.py`: solo arma la aplicación (FastAPI, middleware, el webhook de WhatsApp y el montaje de los routers y del frontend).
  Ya no re-exporta nada: el código vive en `app/`.
- `app/routers/`: las rutas HTTP, una por área (clientes, documentos, empresas, proyectos, usuarios, ingesta, formulario, páginas…).
- `app/services/`: la lógica de negocio (webhook, avisos, buydepa, plantillas, prospectos, documentos, importación CSV…).
  `app/services/bot/` es el bot: `prompts.py` (las instrucciones por paso), `contexto.py`, `generacion.py` (llama al modelo) y
  `respuesta.py` (interpreta lo que contesta el modelo).
- `app/clients/`: acceso a servicios externos (Supabase, WhatsApp, Gmail, mindicador).
- `app/core/`: configuración, autorización, límites de tasa, logging, cabeceras de seguridad y utilidades comunes.
- `frontend/`: páginas HTML (las públicas con plantillas Jinja2 y `partials/`).
- `supabase/schema.sql`: referencia del esquema de la base. Las columnas `movendo_*` figuran como obsoletas: se conservan en la
  base pero ya no se usan.

## Vitrina y viviendas parecidas

- `/viviendas` muestra todas las viviendas disponibles (las semi-nuevas sin fotos al final, con «Fotos próximamente»; el carrusel de la portada solo usa las con fotos) y filtra por texto, nuevo/semi-nuevo, **para vivir o invertir** (arrendada = invertir; desocupada o proyecto nuevo = vivir; sin dato solo aparece en «todas»), **comuna** y **rango de precio**.
- La ficha de una semi-nueva propone hasta 3 **viviendas parecidas**: misma comuna, precio ±15 % y mismo uso (`MARGEN_PRECIO` en `app/services/ficha_proyecto.py`). No publica arriendos ni rentabilidad.

## Ficha de una semi-nueva: detalle, simulador y mapa

- **Detalle de Buydepa** (`app/services/detalle_depa.py`, sin migración): la segunda fase de la sincronización lee `/_web/apartments/{slug}` de todos los activos sin detalle o con más de 7 días y guarda en `datos_externos.detalle` metros interiores y exteriores, piso, orientación, año, comodidades, gastos comunes, contribuciones, promociones y la descripción. La primera corrida tarda unos 4 minutos (la manual muestra el avance).
- La ficha muestra la tarjeta con íconos (varias tipologías: en grilla; en celular, una por vez), la **descripción sin el discurso comercial** de Buydepa (se filtra al mostrar), «Características» y comodidades.
- **Simula tu pago mensual** (`frontend/js/simulador_pago.js`, con las fórmulas de `calculos_credito.js`; solo con `BUYDEPA_MOSTRAR_PIE_PUBLICO`): crédito del banco, parte del pie financiada, cuotas, plazo y tasa (por defecto 4,5 % anual efectiva y 30 años, como la calculadora del CRM). La cuota del pie se muestra sin interés ni gastos operacionales, con su advertencia. No publica arriendos ni rentabilidad.
- **Mapa:** con `GOOGLE_MAPS_EMBED_KEY` (opcional; llave de «Maps Embed API» restringida al dominio) es el de Google; sin ella, OpenStreetMap. La política de cookies cambia sola según cuál esté activo.

## Ficha pública de un proyecto (`/viviendas/{slug}`)
- `app/services/ficha_proyecto.py` + `frontend/proyecto.html`. Muestra galería, etiquetas (subsidios y entrega), las tipologías
  **activas con stock** («Disponible» o «Últimas unidades» hasta 3 unidades; el número exacto nunca se muestra), «Condiciones de compra» (en las semi-nuevas, «¿Cuánto necesitas para el pie?», por partes)
  (ahorro mínimo, reserva, estacionamiento, sala piloto, solo lo que tenga dato), la inmobiliaria y el aviso de valores
  referenciales. Solo proyectos activos; si no existe o está inactivo responde 404 con página amable y `noindex`.
- **El slug es estable** (`Proyecto.slug`, SQL `supabase/migraciones/2026-11-18_proyecto_slug_estable.sql`): la primera vez que un proyecto
  sale en el sitio se calcula del nombre (`mirador-del-sol`; en los semi-nuevos, la dirección + el identificador de la fuente; si dos dan lo
  mismo, ambos llevan el comienzo de su id), la aplicación lo guarda sola (`slug=is.null`: nunca pisa uno existente) y desde entonces **no
  cambia** aunque se renombre el proyecto o aparezca otro con el mismo nombre; un slug guardado queda reservado aunque el proyecto se
  desactive. Si la base aún no tiene la columna, todo funciona como antes (calculado del nombre).
- **Indexación:** las fichas de proyectos nuevos se indexan; las de semi-nuevos (copias de publicaciones de terceros) llevan
  `noindex, follow` y no van en el sitemap, pero **no** se bloquean en `robots.txt` (para que el buscador pueda leer el noindex).
  La cabecera común acepta la variable `robots` (por defecto `index, follow`).
- `GET /sitemap.xml` (`app/services/seo.py`): las páginas públicas (`/`, `/como-funciona`, `/subsidios`, `/viviendas`, `/blog`, `/calculadora` y las tres legales: `/terminos`, `/privacidad`, `/cookies`) y la
  ficha de cada proyecto nuevo activo; si la base falla responde 503 en vez de un sitemap sin proyectos. `GET /robots.txt`: bloquea
  `/api/` (salvo `/api/proyectos-landing`, con la que /viviendas arma sus tarjetas), el CRM, el login y el webhook, y apunta al sitemap.
  robots.txt es una indicación para buscadores, no protege nada: lo privado se protege con sesión.
- Los datos se leen de Supabase con caché de 5 minutos (índice de slugs y ficha por proyecto). Cada visita deja una línea de log
  `Ficha de proyecto | slug=… | origen=viviendas|bot|directo` (el origen sale de `?o=`, con lista cerrada).

## Medición (Google Tag Manager) y cookies del sitio público
- **Píxel de Meta (2026-12-17, variable `META_PIXEL_ID`):** sin la variable NO cambia nada en el sitio. Con ella (en Railway: `META_PIXEL_ID=1102415332870430`, el píxel «QuéSubsidio.cl | Pixel & CAPI» del portafolio JASC SpA; el ID es público), el aviso de cookies gana la categoría **«Publicidad»** (apagada por defecto; «Aceptar todas» la enciende, «Solo necesarias» no) y la versión de la elección sube a 3, así que a quien ya había elegido se le vuelve a preguntar una vez. El código base oficial de Meta (`fbq`) está en `frontend/partials/_cookies.html` (único lugar que lo conoce), se carga **solo si aceptó «Publicidad»** y manda SOLO `PageView`, una vez por página vista: `autoConfig` apagado antes del `init` (el píxel no detecta solo clics, metadatos ni campos de formularios, que en la evaluación llevan RUT, renta, RSH, ahorro y deudas), sin coincidencia avanzada ni otros eventos. Al retirar «Publicidad» se avisa a Meta (`consent revoke`) y se borran `_fbp`/`_fbc`; volver a aceptar en la misma página no repite el script ni el PageView. Solo vive en las páginas públicas que incluyen el parcial: no está en el CRM, el panel, el administrador, «Mi camino» (`/perfil`), el login ni el restablecimiento de contraseña. NO se incluye el `<noscript>` con la imagen de Meta (mandaría un PageView sin consentimiento). `/cookies` (sección «3. Publicidad (Meta)») y `/privacidad` lo explican y `legal.ACTUALIZADO` pasó al 17 de diciembre de 2026: **conviene que el abogado revise los textos**. Pruebas: `tests/herramientas_frontend/cookies_meta.js` (con el parcial renderizado con `meta_pixel_id`) y `tests/test_meta_pixel.py`. Siguiente etapa (no hecha): eventos de conversión y API de conversiones (CAPI) desde el CRM, sin enviar RUT, renta, RSH, ahorro, deudas ni documentos.
- **Verificación del dominio en Meta (2026-12-12):** la página principal (`frontend/home.html`, solo ella) lleva dentro del `<head>` la metaetiqueta `facebook-domain-verification` que pide Meta para verificar `quesubsidio.cl`; no carga nada ni usa cookies. Si Meta entrega otro código, se cambia ahí.
- Variable **`GTM_ID`** (formato `GTM-XXXXXXX`; sin ella, o con un valor que no tenga ese formato, **no cambia nada**: ninguna página carga
  nada de Google ni muestra aviso de cookies; el arranque avisa si la variable existe pero no sirve).
- Con `GTM_ID`, todas las páginas públicas (inicio, cómo funciona, subsidios, viviendas, blog, fichas de proyecto y las legales) muestran un
  aviso de cookies (`frontend/partials/_cookies.html`, incluido desde `_scripts_common.html`) con «Aceptar todas», «Solo necesarias» y
  «Configurar» (hoy una sola categoría opcional: **medición**; la publicidad no se ofrece porque solo se mide con Google Analytics). El CRM, el login y «Mi camino» nunca lo cargan.
- **Consent Mode v2:** todo parte denegado (`gtag('consent','default')` antes que nada). **Google Tag Manager solo se carga si la persona
  acepta la medición** (nunca antes, ni si rechaza); la elección se guarda 12 meses en el navegador (`localStorage`, clave
  `qs_cookies`) y se puede cambiar desde «Configurar cookies» en el pie y en `/cookies`. Retirar el consentimiento borra las cookies de
  medición (`_ga*`, `_gid`, `_gat*`, `_gcl_*`, `_gac_*`, `_fbp`, `_fbc`). Si cambia el texto o las categorías, subir `VERSION` en el parcial
  para volver a preguntar a todos (hoy `VERSION = 2`: las elecciones de la versión 1, que traían «publicidad», se ignoran y se vuelve a preguntar).
- Dentro de Tag Manager hay que configurar GA4 y las etiquetas con **comprobaciones de consentimiento** (`analytics_storage`; `ad_storage`, `ad_user_data` y
  `ad_personalization` quedan siempre denegados: si algún día se hacen campañas hay que volver a ofrecer la categoría). El evento
  `qs_cookies_actualizadas` (`{medicion}`) se empuja al `dataLayer` en cada elección.
- **Eventos de medición** (`window.QSMedir`, definida solo en `partials/_cookies.html`, o sea solo con `GTM_ID`): se anotan **únicamente si la persona aceptó
  «Medición»** (sin elección o con «Solo necesarias» no se agrega nada al `dataLayer`; al retirar el consentimiento se dejan de anotar). Nombres y campos de lista cerrada:
  `qs_contenido_visto` (`tipo` ficha|guia|proyecto, `slug`), `qs_calculadora_usada` (`tipo` solo_subsidio|con_proyecto, `slug` del subsidio o del proyecto; una vez por visita y nunca las cifras), `qs_cta_evaluar` (`origen`: la ruta, cualquier enlace a `#registro`), `qs_fuente_oficial` (`destino`: solo el
  sitio, p. ej. `www.minvu.gob.cl`, y `origen`) y `qs_evaluacion_paso` (`paso` ingresos|resultado|cuenta|sin_cuenta, en `home.html` vía `_medir`). Nunca viajan nombre, correo,
  teléfono, RUT, tramo ni la dirección completa: el filtro descarta cualquier campo que no sea de la lista o cuyo valor no sea texto sencillo. «Mi camino» y el CRM no los emiten.
  Al agregar un evento hay que ampliar la lista, las pruebas (`tests/herramientas_frontend/cookies.js`, bloque 13) y los textos de `/cookies` y `/privacidad` (subir `legal.ACTUALIZADO` y `VERSION_POLITICA`).
- Las páginas legales (`/terminos`, `/privacidad`, `/cookies`) son una primera versión: conviene que las revise un abogado. Si se agrega un
  proveedor o una cookie nueva hay que actualizarlas (`app/services/legal.py` guarda la fecha); las pruebas avisan de varios casos.

## Directorio de subsidios (Fase 1: tablas y ficha pública)
- **Tablas** (`supabase/migraciones/2026-11-05_directorio_subsidios.sql`, la ejecuta el dueño por bloques: A crear + A2 ficha de ejemplo, B comprobar, C revertir,
  D publicar/ocultar el ejemplo): `Fuente`, `Subsidio`, `SubsidioBloque`, `SubsidioDato` (cada dato con valor, unidad, llamado, fuente, estado y fecha de revisión),
  `Guia` y `GlosarioTermino` (estas dos se usarán en fases siguientes). Todas con seguridad por filas y sin políticas: solo el servidor las lee.
- **Ruta pública** `GET /subsidios/{slug}` (`frontend/subsidio.html`, lógica en `app/services/directorio.py`). Solo se lee lo `publicado`. **Reglas al mostrar** (no solo al guardar):
  todos los datos deben estar `verificado` y cada dato/bloque/ficha citar una fuente que exista y sea un enlace **https de un dominio oficial** (gob.cl, bcn.cl, minvu.cl,
  cmfchile.cl, sii.cl); si no, la ficha responde 404 y deja un aviso en el log. Si la revisión de la ficha o de algún dato tiene **más de 90 días** (o falta la fecha o el
  revisor), la ficha se sigue mostrando con un aviso de «pendiente de revisión» y `noindex`, y sale del sitemap.
- **Equivalentes en pesos:** solo para datos en UF, aproximados, con la UF del día de **la página oficial del SII** (sii.cl/valores_y_fechas/uf; si no responde o cambia su formato, respaldo en mindicador.cl) (`app/services/uf.py`: sin ese valor, o con uno de más de 10 días,
  no se muestran pesos; nunca se usa un valor de respaldo).
- **Resiliencia:** lectura guardada 5 minutos; si la base falla se usa la última copia buena (y 503 si nunca hubo una); si las tablas aún no existen se trata como «no hay fichas»
  (404 normal) y el sitemap sigue funcionando. Las fichas vigentes entran al `sitemap.xml`.
- **Por ahora** (hasta que exista el editor del panel, fase 2) una ficha se publica o se oculta con el `update` del bloque D del SQL.

## Editor del directorio (Fase 2: pestaña «Subsidios» del panel de administración)
- **Quién:** solo el dueño (`rol = owner`); el resto recibe 403. Rutas `/api/directorio/...` (`app/routers/directorio_admin.py`, lógica y reglas en `app/services/directorio_admin.py`).
- **Reglas del editor:** una ficha **nace en borrador**; solo se publica si `directorio.validar` no da problemas graves **ni avisos** (todos los datos verificados con fuente oficial y la
  ficha y sus datos revisados en los últimos 90 días). **Cambiar un dato (valor, cifra, unidad, llamado o fuente) lo devuelve a «por confirmar»**: hay que volver a verificarlo, y
  mientras tanto una ficha ya publicada deja de mostrarse. Verificar un dato y «Marcar revisada hoy» guardan la fecha y a la persona autenticada. Las fuentes solo se crean con un enlace https de
  un sitio oficial y su enlace no se edita (se crea otra). La dirección (slug) de una ficha publicada no se cambia y una ficha publicada no se borra.
- **Vista previa** (`GET /api/directorio/subsidios/{id}/vista-previa`, con sesión): la misma plantilla pública con un aviso «VISTA PREVIA» y la lista de lo que falta; no se indexa ni se guarda en caché.
- Cada escritura invalida la copia de lectura pública (la siguiente visita ve el cambio). El texto de las fichas siempre se escapa (nunca se interpreta como HTML).

## Índice y comparación de /subsidios (Fase 3: fichas de compra de vivienda)
- **Fichas nuevas:** `supabase/migraciones/2026-11-05_directorio_fichas_compra.sql` (la ejecuta el dueño: A3 cargar, B3 comprobar, C3 revertir) agrega, **en borrador**, DS1 Tramo 1, 2 y 3 y DS19
  (con DS49 son las cinco de compra de vivienda). Cada cifra y cada frase sale de la hoja de la Fase 0 que el dueño revisó; lo que esa hoja dice que no está confirmado (monto y precio
  máximo del Tramo 3, montos del DS19) no se publica: la ficha lo dice. Una ficha se publica desde Admin → Subsidios (vista previa + Publicar).
- **Página `/subsidios`:** cuando las cinco fichas del `NUCLEO` (`app/services/directorio.py`) están **publicadas y al día**, las tarjetas, el selector por tipo de subsidio (solo si hay más de un
  tipo) y la tabla comparativa se arman con `indice_publico()` desde esas fichas (cifras, equivalente en pesos aproximado, asterisco con el llamado de cada cifra, «Sin dato confirmado» donde falta).
  Si falta o está vencida **una sola**, o la base falla, o `interruptores.DIRECTORIO_EN_SUBSIDIOS = False`, se ve la página fija ya revisada (mismos subsidios): nunca se pierde uno.
  Las fichas de otro tipo (arriendo, etc.) entran solas al índice cuando se publican; con dos o más fichas completas en un mismo tipo, se compara ese tipo en su propia tabla.
- El orden y el color de las tarjetas salen de `orden` y `decreto` de cada ficha.

## Guías y glosario (Fase 5)
- **Páginas públicas:** `/guias` (índice), `/guias/{slug}` y `/glosario` (`frontend/guias.html`, `guia.html`, `glosario.html`; lógica en `app/services/guias.py`). Leen las tablas `Guia` y `GlosarioTermino`.
  Mismas reglas que las fichas, aplicadas **al mostrar**: una guía publicada necesita título, resumen, texto y **al menos una fuente**, y todas sus fuentes deben existir y ser un enlace **https de un dominio
  oficial** (se sumaron `bcentral.cl` y `sernac.cl` a la lista); si no, 404 y aviso en el log. Con la revisión de más de 90 días (o sin fecha o sin revisor) se muestra con aviso «pendiente de revisión»,
  `noindex` y fuera del sitemap. Un término del glosario necesita definición y fuente oficial. Lectura guardada 5 minutos; si la base falla, la última copia buena (503 si nunca hubo); sin tablas = sin guías.
  El sitemap incluye `/guias`, cada guía vigente y `/glosario` solo si hay algo publicado. Texto de las guías: párrafos, viñetas (`- `) y pasos numerados (`1. `).
- **Editor** (solo el dueño; Admin → Subsidios → «Guías» y «Glosario»; rutas `/api/directorio/guias...` y `/glosario...`, lógica en `app/services/guias_admin.py`): nacen en borrador; una guía se publica solo
  sin problemas ni avisos; **cambiar el título, el resumen, el texto o las fuentes de una guía borra su revisión**; marcar revisada registra a la persona autenticada y la fecha; no se repite un término
  (sin mirar tildes ni mayúsculas); lo publicado no se borra. La ficha de subsidio suma **«Verificar todos los datos»** (`POST /api/directorio/subsidios/{id}/verificar-datos`): marca de una vez los datos
  «por confirmar», solo si todos tienen fuente oficial, con tu nombre y la fecha.

## Contenido de las Fases 4 a 6 (vivienda restante, guías, otros subsidios)
- **Tres archivos SQL** en `supabase/migraciones/` que el dueño ejecuta completos (cada uno es repetible y todo entra en **borrador** con los datos **«por confirmar»**; nada se ve hasta que él los verifica y publica en
  Admin → Subsidios): `2026-11-05_directorio_fase4_vivienda.sql` (arriendo DS52; construir: DS49 sitio propio y DS1 Tramos 2 y 3; mejoramiento DS27; rural DS10; Valech; DS1 Tramo 4; y ajustes a las fichas de compra DS1:
  precio máximo y monto promedio del Tramo 3, cifras rotuladas con los dos llamados de 2026), `..._fase5_guias_glosario.sql` (cinco guías y 19 términos) y `..._fase6_otros_subsidios.sql` (ocho fichas ligeras sin
  montos: SUF, Asignación Familiar, Aporte Familiar Permanente, Subsidio Eléctrico, SAP, SUE, Subsidio de Discapacidad <18 y PGU).
- **Regla de contenido:** cada dato sale de una página oficial leída el 2026-11-05 y va con su fuente; **si dos fuentes oficiales dan cifras distintas, la cifra no se publica** (la ficha lo dice o lo omite). No se publican
  fechas de llamados. Las fichas ligeras no llevan montos (se reajustan cada año) y aclaran que el beneficio no es de vivienda.
- Los SQL se generan desde un único conjunto de datos (fuera del repositorio, en la carpeta de trabajo del dueño) que también produce la hoja de verificación con la cita textual de cada cifra.

## «Mi Camino» con las fichas y las guías (Fase 7: opciones A y B)
- **A. Elegir el subsidio:** la pestaña «Subsidios» de `/perfil` (`frontend/mi_camino.html`) ofrece «¿Qué subsidio te interesa?». Con uno elegido, el requisito de **ahorro** y el del **tramo del RSH** salen de su ficha
  (con el equivalente en pesos aproximado, el llamado, la fecha de revisión y el enlace a la ficha). Sin elegir, se ve la lista general de siempre. Los identificadores de los requisitos y la clave del avance no cambian:
  **lo ya marcado se conserva**. La elección se guarda en el dispositivo (`quesubsidio-camino-subsidio`), como el avance.
- **B. «Cómo hacerlo»:** cada requisito enlaza a la guía que lo explica (tramo del RSH, cuenta de ahorro, UF, documentos del crédito), solo si esa guía está publicada y al día.
- **Datos:** `GET /api/mi-camino/subsidios` (público, solo lectura, caché de 5 minutos; `app/services/mi_camino.py`). Solo viajan las fichas completas, publicadas, verificadas y al día con un dato de ahorro mínimo o de tope del RSH
  (dos datos por ficha + fecha de revisión) y los nombres de las guías publicadas. Si la base falla o faltan las tablas responde listas vacías y la página muestra su lista general. La página escapa todo lo que llega de la lectura,
  valida los nombres y arma el enlace a la ficha ella misma (no usa la ruta que venga en los datos).
- **Descargar el listado de clientes (2026-11-19):** botón «Descargar» en la Tabla (la lista que se ve, con sus filtros) y «Descargar…» en la barra de seleccionados: Excel (.xlsx) o CSV. `POST /api/clientes/exportar` (`app/services/exportar_clientes.py`): un ejecutivo solo recibe sus clientes; trae «Teléfono WhatsApp» (solo dígitos con el 56) para aplicaciones de remarketing (p. ej. Wappy). **Por defecto no incluye a quien pidió la baja de WhatsApp** (se puede incluir marcándolo, y entonces sale una columna «Pidió no recibir WhatsApp»). En el CSV un texto que parece fórmula (`=`, `+`, `-`, `@`) sale con una comilla delante; el .xlsx se arma a mano (zip de XML, sin librerías nuevas) y guarda todo texto como texto. Máximo 10.000 por descarga.
- **Cotización con estacionamiento (2026-11-19):** si el proyecto tiene valor de estacionamiento, el modal «Cotizar» ofrece «Agregar el estacionamiento (+N UF)». Con él, el crédito se calcula sobre vivienda + estacionamiento y el desglose termina con «Estacionamiento» y «Valor final con estacionamiento» (PDF, correo y WhatsApp lo muestran igual). Si el proyecto lo **exige** (`estacionamiento_obligatorio`), va siempre incluido. Se pide con `?estacionamiento=1` (vista y PDF) o `"estacionamiento": true` (envío); sin valor de estacionamiento no hay casilla.
- **Cotización: «Configuración comercial» (2026-12-07):** la ventana de «Cotizar» tiene el **tipo de cliente** (Dependiente, Independiente o Fuerzas Armadas; sin él no se puede enviar) y una tabla con la vivienda, el **estacionamiento** y la **bodega** (cada uno con su casilla, su precio de lista, su **descuento manual en UF, $ o %** y su precio final). Los pesos se pasan a UF con la UF del día (sin ella, el descuento en $ se rechaza); ningún descuento puede igualar o pasar el valor de su producto; el descuento de un producto sin marcar no cuenta. La bodega sale solo si el proyecto tiene `Proyecto.valor_bodega_uf` (SQL `supabase/migraciones/2026-12-07_proyecto_bodega.sql`; se escribe en el formulario del proyecto del panel; sin la columna, el listado de proyectos y el guardado siguen como siempre). Con descuento sale el asterisco y `NOTA_OFERTA` (unidades limitadas, sujeta a stock y por tiempo limitado, sin cifras). El correo, el WhatsApp y el PDF traen solo los documentos que **aún faltan** (`DOCUMENTOS_POR_TIPO` en `app/services/cotizacion.py`, sin los que el cliente ya entregó en el CRM; si ya entregó todo, se lo agradece). Parámetros: `tipo_cliente`, `estacionamiento`, `bodega`, `descuento_tipo`/`descuento_valor` (vivienda), `estac_descuento_*` y `bodega_descuento_*` (`uf`, `clp` o `pct`). El PDF se compacta solo hasta caber en una hoja. «Cotizar a varios» no lleva descuento ni lista.
- **Correo y PDF del cliente (2026-12-07, diseño del dueño):** el correo lleva el logo, «Hola <primer nombre>», el resumen (vivienda, estacionamiento y bodega con su descuento, «Valor total de compraventa», subsidio, ahorro, pie y crédito; lo que resta lleva «–», los pesos van exactos y la nota al pie dice «UF referencial del dd/mm/aaaa: $X · Equivalencias aproximadas»), la reserva, la lista de documentos y su ejecutiva. El PDF tiene **dos hojas**: la 1 con la cotización (sin RUT, correo ni teléfono del cliente) y la 2, «Avancemos con tu vivienda», con los documentos (solo si se eligió el tipo de cliente). Los documentos van agrupados («Antecedentes personales» y «laborales»; `DOCUMENTOS_POR_TIPO` en `app/services/cotizacion.py`), con casilla (marcada y «Recibido» si el cliente ya lo entregó), y «Obtener certificado» lleva a las fichas de ChileAtiende (`ENLACE_RSH`, `ENLACE_CMF`). Textos legales: `DESCARGO` (PDF) y `DESCARGO_CORREO`.
- **Recordatorio con hora (2026-11-19):** el recordatorio puede llevar hora («llamar a las 14:00»): `Cliente.recordatorio_at` guarda `AAAA-MM-DDTHH:MM:00+00:00` con la hora tal como se escribió (hora de Chile; la parte de la fecha no se mueve, así todo lo que compara fechas sigue igual). Con «Avisarme por WhatsApp» el aviso se **programa** (por defecto 10 min antes; 0, 5, 10, 15, 30 o 60) en `RecordatorioAviso` (SQL `supabase/migraciones/2026-11-19_recordatorio_aviso.sql`); `bucle_recordatorios` (`app/services/recordatorios.py`) manda cada minuto los que llegaron, una sola vez, y descarta los atrasados más de 3 horas. Cambiar o quitar el recordatorio cancela el aviso pendiente (`DELETE /api/clientes/{id}/recordatorio-wa`). Sin el SQL, los recordatorios con fecha funcionan igual y el aviso por WhatsApp responde un error claro al programarlo.
- **«Tienes N leads nuevos» (2026-11-19):** al terminar una carga de Excel real o un «Repartir…», cada persona a la que le tocaron clientes recibe UN WhatsApp (`app/services/aviso_leads_nuevos.py`, con la plantilla de avisos que ya existe: no hace falta una nueva). No se avisa a quien se los asignó a sí misma ni a quien no tiene celular; de noche espera al horario de avisos.
- **Calculadora de comisiones (antes «Estimador», 2026-11-19):** en cada plan se elige la propiedad que se vende (buscador de proyecto/dirección con su valor en UF, `propiedades` de `GET /api/comisiones/planes`) o se escribe el precio en UF; manda sobre el valor promedio del plan y queda guardado en el navegador (`comisiones_propiedad`).
- **El bot averigua antigüedad y deudas (2026-11-18):** en el paso INICIO pregunta «¿hace cuánto estás en ese trabajo?» (`antiguedad_meses`) y, después de la renta, «¿tienes deudas?» y cuánto paga al mes (`tiene_deudas`, `deuda_mensual`). No descalifica ni cambia el paso. Se validan antes de guardarse (`_limpiar_credito` en `app/services/prospectos.py`; un valor absurdo se descarta) y quedan en el blob `Prospecto.datos` (sin columna nueva): la lista de clientes los lee con `alias:datos->clave`. «Sujeto de crédito» suma la cuota mensual de deudas al dividendo para el sueldo requerido; la ficha muestra «Antigüedad laboral» y «Deudas».
- **Vista Tabla (2026-11-18):** la columna Temperatura va entre la casilla y el nombre y muestra solo el círculo (el motivo, al pasar el mouse); el botón de WhatsApp de la columna Teléfono es solo el ícono.
- **Mi Camino v2 (2026-11-18): cuestionario → tus subsidios → tu ruta, y avance en la cuenta.** `/perfil` ahora parte con 6 preguntas (qué quiere hacer, mayor de 18 con cédula, qué tiene hoy —sin vivienda / sitio / vivienda—,
  tramo del RSH, si ya usó un subsidio, ahorro en UF o pesos). `POST /api/mi-camino/evaluar` (público, límite 30/min por IP, **no guarda ni registra las respuestas**) compara con las reglas de `app/services/elegibilidad.py` y devuelve
  por subsidio **puede / podría (y qué falta) / por ahora no (y por qué)**. Las reglas están en el código pero llevan un **candado**: si el ahorro o el tope del RSH de la ficha publicada ya no coinciden con la regla, ese subsidio no recibe
  veredicto (`sin_verificar`) hasta revisarlo. Solo «comprar» tiene ruta con lista de requisitos (subsidio elegido, o «solo crédito hipotecario» para seminuevos/usados); los demás objetivos (construir, arrendar, mejorar, rural) muestran las tarjetas y
  enlazan a la ficha. Quien ya venía usando la lista (avance o subsidio guardados) sigue en ella; «lista general» siempre está a un clic.
  **Con sesión** (familia, no CRM): `GET/PUT/DELETE /api/mi-camino/avance` (`app/services/avance_camino.py`, tablas `progreso_usuario` y `camino_eleccion`, SQL `supabase/migraciones/2026-11-18_mi_camino_cuenta.sql`) guardan solo los requisitos marcados y el
  subsidio/ruta/objetivo elegidos, cada uno con la hora del cambio: **gana lo más reciente por requisito** entre dispositivos; las respuestas del cuestionario **nunca** se suben. Botón «Borrar mi avance guardado». La sesión se verifica con la clave del servidor
  (`_uid_desde_jwt` usa la anónima si existe y si no la del servidor). Sin el SQL, las rutas de avance responden 503 y la página sigue guardando en el dispositivo. `/?acceso=1` abre el cuadro de acceso. Política de privacidad actualizada (2026-11-18).

## Rol revisor en el panel del directorio (persona administradora)
- Editar, publicar, ocultar, archivar, borrar y manejar fuentes sigue siendo **solo del dueño**. Una persona con rol **administrador** actúa como **revisora**: ve todo (borradores y vista previa) y puede **verificar datos**
  («Verificar» y «Verificar todos los datos») y **marcar revisadas** fichas y guías; queda su nombre y la fecha. Quien revisa no publica. Un ejecutivo no accede a nada de esto.
- Servidor: doce rutas de `/api/directorio/...` aceptan dueño o administrador (`_revisor` en `app/routers/directorio_admin.py`); el resto exige al dueño (403 «Solo el dueño»). El panel (`frontend/admin.html`) muestra el
  «Modo revisión»: oculta lo que solo puede hacer el dueño y bloquea los campos; si alguien llama a la API a mano, el servidor igual responde 403.

## Calculadora de ahorro y pie (`/calculadora`)
- Página pública e indexable (en el sitemap y enlazada desde el pie, las fichas de subsidios de compra, la ficha de cada proyecto y «Mi Camino»). El cálculo ocurre **en el navegador**: lo que
  la persona escribe (su ahorro) no viaja al servidor ni queda en la dirección (la dirección solo guarda `?subsidio=`, `?proyecto=` y `?tipologia=`).
- Datos (lecturas públicas, caché de 5 minutos; `app/services/calculadora.py`): `GET /api/calculadora/subsidios` (fichas de COMPRA publicadas, completas y al día, con `ahorro_uf` y
  `precio_maximo_uf` numéricos —el DS19 trae su ahorro solo como texto— y la UF de hoy) y `GET /api/calculadora/proyectos/{slug}` (ahorro/pie, reserva, estacionamiento y, por tipología con
  stock, precio, subsidio informado y plan de pago desde la etapa; nunca el stock). La lista de proyectos sale de `/api/proyectos-landing`.
- **Regla del dueño (2026-11-05, confirmada):** con CUALQUIER subsidio, su ahorro mínimo cuenta como parte del pie del proyecto (se necesita el MAYOR de los dos) y **el pie es ese ahorro MÁS el
  subsidio**. El monto del subsidio solo se suma si la inmobiliaria lo informa para ESE subsidio y el proyecto lo acepta: `calculadora.TIPO_PROYECTO` dice qué `Tipologia.tipo_subsidio` y qué
  aceptación (`acepta_ds1_t23`, `acepta_ds19`) corresponden a cada ficha (DS1 Tramo 2 y 3 → `ds1_t23`; DS19 → `ds19`); el DS49 y el DS1 Tramo 1 y 4 no tienen monto informado, así que solo se calcula
  el ahorro. Un `ambos` trae un solo monto que no se sabe de cuál es y nunca se suma. Sin monto informado no se inventa ninguna cifra. El DS19 trae su ahorro solo como texto (depende del caso): manda el del proyecto.
  La columna `Proyecto.subsidio_ds1_t23_uf` **no se lee**: ninguna pantalla la carga y su ausencia en la base rompería la ficha.
- El cálculo es la función pura `calcular()` de `frontend/calculadora.html` (probada con `tests/herramientas_frontend/calculadora.js`); lo que viene del servidor se escapa siempre al dibujar.
  Sin UF no se muestran pesos y el ahorro solo se puede escribir en UF; sin directorio la página lo avisa y sigue en pie.

## Notas internas del cliente (CRM)
- Tabla `NotaCliente` (`supabase/migraciones/2026-11-01_nota_cliente.sql`). Rutas en `app/routers/clientes.py`: `GET` y `POST /api/clientes/{id}/notas`,
  y `PATCH` y `DELETE /api/clientes/{id}/notas/{nota_id}`. Solo las ve y usa quien puede usar al cliente (administrador, owner y el ejecutivo dueño); nunca salen en un correo ni mensaje.
- **Editar:** solo quien escribió la nota (ni el administrador ni el owner editan notas ajenas; una nota sin autor no la edita nadie). **Borrar:** quien la escribió, el administrador o el
  owner. El borrado es definitivo (no hay papelera) y la edición no deja marca de «editada»: si se quisiera, hay que agregar una columna `editada_en` (SQL aparte).
- El servidor valida de nuevo todo: el texto (1 a 2000 caracteres), que la nota pertenezca a ese cliente y quién es el autor; el registro (log) anota quién editó o borró, nunca el texto.
- En la pantalla (`frontend/index.html`) «Editar» y «Borrar» aparecen solo cuando corresponde; borrar pide confirmación y el texto se muestra siempre escapado.

## Clientes interesados (2026-12-17; panel de administración → «Interesados», solo owner y administradores)
- Pestaña nueva en el menú lateral de `/admin.html` (después de «Comisiones»); `GET /api/clientes-interesados` (`app/routers/interesados.py`, lógica en `app/services/clientes_interesados.py`; solo lectura). Dos listas, con filtros por ejecutivo, proyecto, «solo sin atender» y «mostrar también cerrados»:
  **Documentos enviados** (todo cliente con al menos un documento vigente, de todos los ejecutivos: documentos recibidos contra requeridos —los mismos que pide el bot, según lo que se sabe del cliente—, lo que falta al pasar el mouse, los «sin clasificar», fecha del último documento y atención) y **Solicitan ejecutivo** (`Prospecto.quiere_contacto_ejecutivo`, con la fecha en que lo pidieron).
- **Atendido** = después de la referencia (el último documento, o cuando pidió ejecutivo) una PERSONA del equipo hizo algo: una llamada contestada, una nota (las del bot y del sistema no tienen usuario y no cuentan), una cotización o un cambio de estado hecho a mano (los que sube el bot solos —Sin contactar, Primer WA, Interesado, Enviando docs, Por evaluar— no cuentan). Si nadie lo hizo: «reciente» antes de 24 h, amarillo desde 24 h, rojo desde 48 h; atendido en verde, con cuánto tardaron. Orden: primero los sin atender (el que lleva más esperando arriba), después los atendidos.
- **Cerrados** (ocultos por defecto; se ven con «Mostrar también cerrados (ganados y perdidos)»): archivados y los estados No interesado, No califica, Cierre perdido, Descartado y **Cierre ganado** (la venta ya se logró; sus documentos siguen guardados pero no queda nada por atender). «Aprobado» sigue visible. Se decide en `ESTADOS_CERRADOS` de `clientes_interesados.py`.
- `Prospecto.pidio_ejecutivo_en` (SQL `supabase/migraciones/2026-12-17_pidio_ejecutivo_en.sql`) se guarda la PRIMERA vez que el cliente pide ejecutivo (en `actualizar_datos_prospecto`, de mejor esfuerzo: si falla no rompe la conversación). A quienes ya lo habían pedido se les puso una fecha aproximada (su último mensaje): la pantalla la marca con «≈».

## Caché del navegador (2026-12-12)
- Las páginas, scripts y estilos del frontend (`.html`, `.js`, `.css`: el montaje estático `app/core/estaticos.py` y las rutas `/panel`, `/perfil` y `/reset-password`) se sirven con `Cache-Control: no-cache`: el navegador guarda la copia pero **pregunta siempre** si hay una versión nueva (el servidor responde 304 sin reenviar si no cambió, por el ETag). Antes no llevaban ninguna instrucción y Chrome podía seguir mostrando horas la copia vieja de una página después de publicar. Las imágenes y demás archivos siguen como siempre.
- El panel abre el CRM y las herramientas dentro del marco con `v=2` en la dirección, y Herramientas carga `calculos_comision.js?v=2`: es una dirección nueva para el navegador, así no usa las copias viejas guardadas antes de esta regla. Si algún día cambia otra vez la forma de servirlas, se sube ese número.

## Vistas del panel de clientes: Tabla, Pipeline y Original (`frontend/index.html`)
- El selector de la barra del panel tiene tres vistas sobre **los mismos clientes y los mismos filtros de arriba** (búsqueda, proyecto, ejecutivo, estados, pestañas Mis clientes / Todos / Descartados): **Tabla**
  (bandeja con 16 columnas, las opcionales se eligen en «Columnas» y se recuerdan en el navegador), **Pipeline** (tablero por etapa con tarjetas que se arrastran) y **Original** (la pantalla de siempre,
  sin cambios). **Se entra en Tabla** (el orden del selector es Tabla, Pipeline, Original) y el navegador recuerda la última vista elegida (`localStorage` `crm-vista`); una dirección con `?vista=tabla|pipeline|original` manda
  sobre lo recordado (así la usa el panel `/panel`); al entrar, la dirección se limpia a `/index.html` y la vista pedida queda recordada. La pestaña **Inbox** usa su tabla de siempre en las tres.
- **Banner del proyecto (2026-12-12):** al entrar a los clientes de UN proyecto (no en «Todos los clientes»), arriba de «Leads» se ve un banner con la foto del proyecto (la que se sube en el panel, en «Editar proyecto» → imagen; campo `imagen_url`) a la derecha, su nombre a la izquierda sobre un velo que sigue el tema claro/oscuro, y Solo en las vistas Tabla y Pipeline (no en Original ni en Inbox). **Sin foto no se muestra nada** (la pantalla queda como siempre); la foto solo se usa si su dirección empieza con `https://`, el nombre se muestra como texto y, si la foto no carga, el banner se esconde. Al entrar, la foto se refresca con la de `/api/proyectos`. **Un clic en el banner** (o en el botón «Ver foto», que es el que se alcanza con el teclado) abre la foto completa en una ventana (`#visor-banner`: diálogo accesible; se cierra con la ✕, un clic afuera de la foto o Escape, y el foco vuelve al botón).
- **Etapa** de un cliente (`etapaDe`): *Nuevo* y *Contactado* salen solos de lo que ya pasó por WhatsApp; *En evaluación*, *Aprobado*, *Cotización enviada*, *No interesado* y *Rechazado* salen del **estado de gestión**
  que cambia el equipo (los bancos responden por ahí). «Cotización enviada» es un estado de gestión nuevo (`cotizacion_enviada`; el servidor no tiene lista cerrada, así que no necesitó cambios).
  Al soltar una tarjeta se guarda ese estado con `PATCH /api/clientes/{id}`; si el servidor falla, la tarjeta vuelve a su columna. *Nuevo* lo asigna el sistema: no se puede devolver a Nuevo a quien ya fue contactado.
  *Cerrados* (No interesado y Rechazado) quedan en una sección propia del Pipeline y aparecen en la Tabla al elegir esa etapa, aunque el filtro «Estado gestión» de arriba los esconda por defecto.
- **Menú lateral fijo y ocultable** (`frontend/js/menu_lateral.js`, en `/panel` y en `/admin.html`): el menú no se mueve al bajar por la página (así «Panel Comercial» / «Panel Admin» siempre se ven) y se esconde con ««» (vuelve con el botón ☰ de arriba a la izquierda); se recuerda en el navegador (`crm-menu-oculto`); sin el menú el contenido ocupa todo el ancho, y en el celular parte escondido si nunca se eligió. En las listas de proyectos de los modales de usuarios y ejecutivos hay un buscador de proyectos.
- **«Todos los clientes» en el menú lateral de `/panel`** (debajo del logo, sobre las empresas; **un solo botón**: la vista Tabla o Pipeline se elige dentro del CRM; ya no hay fila «Todos los clientes» dentro de la lista de proyectos): abre el CRM sin empresa ni proyecto, o sea **todos los clientes de todos los proyectos que la persona puede ver** (el servidor filtra por rol: un ejecutivo ve solo los suyos).
  Se guarda en `sessionStorage` como una empresa sin id marcada `_global` + «Todos los proyectos»; el CRM entiende «sin empresa» como «sin filtro» (`_esContextoGlobal`, `_textoMigas`), no pide las inmobiliarias de esa empresa y muestra «Todos los clientes · todas las empresas». La fila «Todos los clientes» dentro de la lista de proyectos sigue existiendo y es la vista de esa empresa/inmobiliaria.
- **Cuántos clientes se cargan:** `GET /api/clientes` lee **todos** los clientes de a páginas de 1.000 (`leer_en_paginas` en `app/services/clientes_vistas.py`; antes la base cortaba en silencio en 1.000 y los más antiguos desaparecían), hasta `MAX_CLIENTES_LISTA` = 10.000 (el mismo número está en `index.html`):
  si se llega al tope, un aviso sobre la tabla dice que hay más. La Tabla y «Original» paginan de a 30. El **Pipeline** muestra primero los 20 más recientes de cada columna; si hay más antiguos dice cuántos están ocultos y ofrece «Mostrar todos» (pregunta antes si son más de 300); cada columna también tiene «Ver 20 más».
- **Estados de gestión** (`_EG_MAP` en `index.html`, en este orden): Sin estado, **Sin contactar**, **Primer llamado**, Primer WA, Interesado, **Sin RSH**, **Creando RSH**, Enviando docs, En evaluación, Aprobado, Cotización enviada, **Compra**, No interesado, **No califica**, **Cierre perdido**, Rechazado (los seis primeros en negrita los pidió Operaciones).
  **Compra** es una etapa abierta propia: la fila o tarjeta lleva una línea verde alrededor; la cotización no la pisa, no recibe temperatura ni remarketing y no se reasigna en bloque. Solo la pone una persona.
  Etapa: Sin RSH, Creando RSH y Primer llamado cuentan como «Contactado»; No interesado, No califica, Cierre perdido y Rechazado son etapas **cerradas** (salen de las listas normales y el Pipeline las ofrece en «Cerrados»). «Sin contactar» no decide la etapa: manda lo que ya pasó por WhatsApp (igual que «Sin estado»).
  **Automático:** los clientes nuevos (carga, formulario web, creación manual) quedan en «Sin contactar» y el **primer WhatsApp** (`POST /api/clientes/{id}/enviar-wtsp`) los pasa a «Primer WA» solo si estaban sin estado o «Sin contactar»; un estado que la persona ya eligió nunca se pisa. El servidor sigue sin lista cerrada de estados (pendiente de confirmar).
  **El estado elegido se mantiene:** al cambiarlo, también cambia en la lista en memoria (antes, al volver a dibujar —nota, editar, otra pestaña— se veía el anterior aunque en la base estuviera bien); si el servidor rechaza el cambio, queda el anterior.
- **Buscar encuentra a todos:** al escribir en el buscador (nombre, RUT o teléfono) aparecen también los clientes en estados que normalmente se esconden (cerrados), con **línea punteada** y el estado más destacado; el Pipeline abre solo su sección «Cerrados» mientras se busca.
- **A quién se asigna:** «Asignar ejecutivo» (una o en bloque) y los repartos solo ofrecen ejecutivos que tienen el proyecto del cliente (directo o por su inmobiliaria); administración y owner siempre. En la carga/reparto lo filtra el servidor (`ejecutivos_disponibles`).
- **Pipeline:** cada tarjeta muestra la **última nota** (con autor, hace cuánto y cuántas más hay; viaja `nota_ultima` con el comienzo, 200 caracteres, en `GET /api/clientes`) y un clic en la tarjeta abre la **ficha** del cliente (RUT, teléfono, correo, proyecto, tipología, etapa, estado, ejecutivo, ahorro, próxima acción y última nota, con «Ver notas» y «Editar cliente»).
- **Chatbot de WhatsApp para todos:** «Ver conversación», «Contexto del bot», «Enviar plantilla WhatsApp» (en la fila, la tarjeta, la barra de acciones en bloque, el encabezado y el embudo de «Original») y «Reenviar WA» están abiertos a **todas las personas con sesión** (`_puedeChatbot()` en `index.html`); un ejecutivo solo puede usarlos con sus propios clientes (el servidor lo exige con `exigir_cliente`). Siguen siendo solo de administración y owner: asignar, descartar/restaurar, repartir y borrar documentos.
- **Estimador de comisiones (Herramientas → «Estimador de comisiones»):** calcula cuánto gana un broker por las ventas que espera concretar, con los planes de la planilla «Estimador de Comisión Broker» (valores brutos). Los planes (ticket en UF, porcentaje, bono «cada 2 ventas», bono «cada 3-5 ventas» y la condición de pago) viven en la tabla `PlanComision`, y a qué proyectos aplica cada uno en `PlanComisionAsignacion` (una fila por proyecto o por inmobiliaria entera); ambas se crean y cargan con `supabase/migraciones/2026-11-14_comisiones.sql` y los montos se cambian con un `update`, sin tocar el sistema. Un proyecto SIN asignación usa el plan «entrega futura» o «entrega inmediata» según el estado de sus etapas (los dos si tiene de ambos tipos); las excepciones son todos los proyectos de la inmobiliaria Seminuevos y Viñedos de Rengo (DS19 y DS1). `GET /api/comisiones/planes` entrega, para cada persona, solo los planes de los proyectos que puede ver (administración, todos y además los proyectos que quedaron sin plan). El cálculo (`frontend/js/calculos_comision.js`, probado contra la planilla al peso) es: comisión por venta = ticket × % × UF; el bono se gana **cada 3 ventas completas** del plan (con 3 ventas, uno; con 6, dos; el antiguo bono «de 2 ventas» ya no se usa); total = ventas × comisión + bonos. Las ventas anotadas se recuerdan en el navegador.
- **Comisiones de vendedores (2026-12-05; panel de administración → «Comisiones», solo owner y administradores; `app/services/comisiones_vendedores.py`):** lo **ganado** son las ventas en «Compra» que owner o un administrador **confirmó** (tabla `VentaConfirmada`, SQL `supabase/migraciones/2026-12-07_venta_confirmada.sql`; al confirmar se puede anotar el precio final, p. ej. con descuento; si el cliente sale de «Compra» y vuelve, se confirma de nuevo; `PUT /api/comisiones/vendedores/ventas/{cliente_id}`); las compras sin confirmar salen aparte (filtrable por mes según cuándo se marcó) y la **proyección**, aparte, los de «Aprobado» y «En evaluación». La comisión se define **por proyecto** (% del valor de lista de la tipología, o UF fijas) en la tabla `ComisionVendedor` (SQL `supabase/migraciones/2026-12-05_comision_vendedor.sql`); sin ella, el cliente sale «por confirmar» y no se suma. Cuenta para quien tiene hoy al cliente. **Planilla de comisiones (2026-12-08; SQL `supabase/migraciones/2026-12-08_planilla_comisiones.sql`):** cada fila de `PlanComision` trae ticket (UF), `porcentaje_comision` («%» de la planilla), `porcentaje_broker` («% Comisión Broker»), condición y bono; la comisión por venta es ticket × % × % broker (en UF, fija por venta; con dos filas en un proyecto se elige primero por **entrega** —columna `entrega` de `PlanComision`, SQL `supabase/migraciones/2026-12-08_plan_entrega.sql`: Vértice I = entrega inmediata y Vértice II = futura, según el estado de la etapa del cliente— y después por el ticket más cercano al precio de la venta; sin precio, o con un empate, no se adivina y queda «por confirmar»). Precedencia: la comisión propia del proyecto (`ComisionVendedor`) reemplaza a la de la planilla; sin ninguna, queda «por confirmar». Los **bonos** son uno por cada 3 ventas confirmadas de un mismo plan por vendedor (`bonos` y `bonos_clp` en la respuesta, en pesos). **Estimador en Excel** (`app/services/comisiones_excel.py` y `xlsx_basico.py`, sin librerías): `GET /api/comisiones/vendedores/{usuario_id}/excel?mes=` entrega un libro como la planilla del dueño, con la UF editable en la celda B6, «N° Ventas Estimadas» (parte con las ventas confirmadas), fórmulas vivas (comisión por venta, bonos cada 3 ventas, total) una sección «+ Bonos adicionales» (nombre y monto de bonos de campaña o de temporada, que se suman al «TOTAL A GANAR») y una segunda hoja con las ventas confirmadas; el correo lo adjunta junto al PDF cuando hay planes cargados. **Documento por vendedor** (`app/services/comisiones_documento.py`): botones «Descargar PDF» y «Enviar por correo» en cada fila (el envío se **bloquea** mientras alguna venta confirmada no tenga su comisión definida por el administrador; descargarlo para revisarlo sí se puede); el PDF lista sus ventas confirmadas con comisión (fecha, cliente, proyecto, valor, comisión, total en UF y pesos aproximados) y, si ganó bonos, una tabla de bonos con el total a ganar (el correo, el PDF y el Excel llevan al pie dos comentarios con asterisco: «* Valor en bruto (sin descuentos previsionales)» y «** El cálculo de UF se considera el último día hábil del mes en que se concretó la venta»; el «precio final» del PDF se marca con «†») y el correo lo manda desde la cuenta de quien lo envía al correo que el vendedor tiene en el CRM (queda en el log de correos con tipo `comisiones`); rutas `GET /api/comisiones/vendedores/{usuario_id}/documento?mes=` y `POST .../enviar`. Rutas `GET /api/comisiones/vendedores?mes=` y `PUT /api/comisiones/vendedores/proyectos/{id}` (`valor` vacío la quita). Sin la tabla, la pantalla avisa y nada más cambia.
- **Cotizar a varios clientes a la vez:** en la barra de la «Tabla», «Enviar cotización» con **un** cliente marcado abre su cotización de siempre; con **varios** abre la ventana «Cotizar a N clientes» (`frontend/js/cotizar_lote.js`). Primero **revisa** (`POST /api/cotizaciones/lote/revisar`, no envía nada): quién está listo (tiene tipología con valor, etc.) o por qué no, su correo y por dónde saldría el WhatsApp. Luego se eligen los canales y **envía de a uno** con avance en vivo (`POST /api/cotizaciones/lote/enviar`, eventos `data: {json}`); un cliente con problema no frena a los demás, y quien recibe algo por cualquier canal pasa a «Cotización enviada» (cada intento queda en la tabla `Cotizacion`). Máximo 40 por vez (`MAX_LOTE`); un ejecutivo solo cotiza a sus clientes. **Correo:** al correo registrado del cliente, con el PDF adjunto. **WhatsApp:** dentro de las 24 h desde su último mensaje, el PDF como mensaje libre; fuera de ese plazo, la plantilla con documento de la variable **`TEMPLATE_COTIZACION_WA`** (vacía = no se usa y ese cliente no recibe WhatsApp, con el motivo explicado). La plantilla en Meta debe ser de categoría Utilidad, idioma `es_CL`, con **encabezado de tipo Documento** y 2 variables de texto en el cuerpo ({{1}} nombre del cliente, {{2}} proyecto).
- **Registro de asignaciones de clientes** (tabla `LogAsignacionCliente`, SQL `supabase/migraciones/2026-12-03_log_asignacion_clientes.sql`): un disparador de la base anota cada cliente creado (`estado = nuevo`) y cada cambio de ejecutivo (`reasignado`), con RUT, ejecutivo de origen y destino, y `estado_gestion`, `estado_cliente` (`estado_crm`), primer WhatsApp, proyecto y tipología tal como estaban ANTES del cambio. Cubre cualquier vía (carga, reparto, asignación manual, formulario, chatbot, SQL a mano). Si el registro falla, el cliente nuevo se crea igual y la reasignación se rechaza. Sin pantalla: se consulta en Supabase.
- **Temperatura de cada cliente (0–99)** (`app/services/temperatura.py`, columnas `temperatura`, `temperatura_base`, `temperatura_en`, `temperatura_motivo` de `Cliente`; SQL en `supabase/migraciones/2026-11-17_temperatura_y_llamadas.sql`): cuánto conviene contactarlo AHORA; mide interés, no avance. Señales que suman (contactado, respondió, respondió en 48 h, pasó el filtro del bot, llamada contestada) y hitos que fijan un piso (interactúa tras la propuesta → 70+, envía documentos → 85+, pide ejecutivo → 99 hasta que alguien le contesta una llamada); sin interacción por más de 7 / 14 días se enfría 15 / 30. Sin temperatura desde «Enviar a evaluar», en cerrados y archivados. Se recalcula al pasar algo (paso del bot, pedir ejecutivo, cambio de estado, llamada) y cada 10 minutos para todos (`bucle_temperatura`, solo escribe lo que cambió, agrupado por valor). En pantalla: círculo con semáforo (blanco 0 · rojo 1–39 · amarillo 40–69 · verde 70+) y el motivo, en el Pipeline, la Tabla (columna «Temperatura») y la ficha, y el orden «Más calientes primero».
- **Registro de llamadas** (`app/routers/llamadas.py`, tabla `LlamadaCliente`): botón «Registré una llamada» en la Tabla (junto al teléfono) y en el menú «⋯» del Pipeline: contestó / no contestó / buzón / número incorrecto + nota (500). Cuenta como contacto («Sin contactar» pasa a «Primer llamado») y recalcula la temperatura al instante. El autor y el cliente salen de la sesión y de la ruta.
- **Sujeto de crédito y sueldo requerido** (`app/services/credito.py`, se calcula al listar clientes: `credito_estado`, `credito_motivo`, `sueldo_requerido_banco`, `sueldo_requerido_mutuaria`): trabajo estable (lo que el bot guarda en `trabajo_indefinido`; si algún día se guarda `antiguedad_meses`, se exigen 6 meses), sueldo informado (`renta_mensual`) y sueldo suficiente para la propiedad que le interesa (su tipología o la más barata de su proyecto). Se supone pie del 10 % y el resto en crédito hipotecario con la misma tasa y plazo de la calculadora de crédito (4,5 % anual efectivo, 30 años); el dividendo puede ser hasta el 30 % del sueldo en un banco y el 25 % en una mutuaria (esta pide más sueldo). Estados: cumple · solo banco · no cumple · faltan datos. Se ve como chip en la columna «Crédito» de la Tabla y en la ficha. Es de apoyo: no reemplaza al banco.
- **«Volvió a cotizar»** (`marcar_recotizados` en `app/services/importacion_csv.py`, columna `Cliente.recotizo_en`): al cargar un Excel, el cliente que ya existía no se duplica; queda marcado, con una nota del sistema, y su temperatura lo cuenta como interés renovado durante 7 días. La revisión previa no marca a nadie.
- **Seguimiento automático** (`app/services/seguimiento_auto.py`; APAGADO por defecto con `SEGUIMIENTO_AUTOMATICO`; SQL en `supabase/migraciones/2026-11-17_seguimiento_y_recotizacion.sql`): cada 10 minutos y de 9 a 19 h (Chile) (A) avisa por WhatsApp al ejecutivo y a administración de los clientes con más de 24 h «Sin contactar» (una vez por asignación, con nota del sistema) y, si `TEMPLATE_SIN_ATENDER_WA` tiene una plantilla de Meta de solo texto, se la envía al cliente (cuenta como su primer WhatsApp); (B) con `TEMPLATE_REMARKETING_WA`, escribe a los clientes abiertos y contactados que llevan más de 7 días sin responder ni volver a cotizar (no se repite antes de 7 días). Nunca escribe a quien pidió la baja; tope de 25 alertas y 20 remarketing por ciclo; el cliente se reclama en la base antes de enviar. **Máximo 2 mensajes de remarketing por cliente** (columna `Cliente.remarketing_envios`, SQL `supabase/migraciones/2026-11-29_remarketing_envios.sql`, que debe correr antes de publicar).
- **Seminuevos de Buydepa** (`app/services/buydepa.py`): se leen del contrato público `GET {BUYDEPA_API_BASE_URL}/_web/apartments?page=N&pageSize=1000` (sin recorte geográfico, todas las páginas; `listPrice` en UF; `state` distinto de `available` = no disponible). Cada departamento sigue siendo un proyecto (`Proyecto.fuente_externo_id` = id de Buydepa, código `buydepa-<id>`). Fotos (`_elegir_imagenes`): las `standard` de `post-remodeling`, si no las de `legacy` y, mientras no existan, las `standard` de `inspection` como respaldo (nunca pisan otras ya guardadas); `pre-remodeling` y las 360° no se usan. Un seminuevo nunca tiene sala piloto (`tiene_piloto = false`, también se corrige en los existentes); el bot no recibe montos de subsidio de proyectos sin subsidio, nunca inventa uno (antes salían 700 UF) y para una vivienda semi-nueva no afirma si el pie se paga de una vez o en cuotas (lo confirma el ejecutivo); `subsidio_tipo` de las plantillas dice «Sin subsidio», no «DS19», si el proyecto no tiene subsidio. La descarga solo es «íntegra» si lo acumulado coincide con `pagination.total`: solo entonces se da de baja lo que ya no aparece, y nunca más de `BUYDEPA_MAX_BAJAS_PCT` (entero de 1 a 100; 25 por defecto; vacía o inválida vuelve a 25 y deja un aviso en el log) de los activos de una vez: justo en el límite sí se da de baja; si lo supera, no se da de baja nada y la corrida queda `parcial` con el motivo en el detalle de `ScrapingLog` (se repite cada intervalo hasta que se sube la variable o se desactivan a mano). Reintenta 429 (respeta `Retry-After`), 5xx y tiempos agotados. Corre sola cada `BUYDEPA_SYNC_INTERVAL_HOURS` (3 por defecto, 0 la apaga; usa `ScrapingLog` para no repetir tras un reinicio y marca `Origen: programado|manual` en el detalle) y también a mano desde el panel. Variables: `BUYDEPA_API_BASE_URL`, `BUYDEPA_API_KEY` (opcional; `X-Api-Key` solo si tiene valor), `BUYDEPA_SYNC_INTERVAL_HOURS`, `BUYDEPA_MAX_BAJAS_PCT`.
- **Datos de los seminuevos** (`app/services/seminuevos.py`; columnas `Proyecto.datos_externos` y `Proyecto.datos_internos`, migración `supabase/migraciones/2026-11-28_proyecto_datos_buydepa.sql`, que debe correr antes de desplegar): la sincronización guarda lo que ya trae el listado, mezclando sin pisar otras claves. `datos_internos` (identificador, inmobiliaria dueña, tags comerciales, descuento) **nunca** sale a una ruta pública, a la pantalla ni a un log: ninguna lectura que llegue al navegador puede pedirla. `ahorro_minimo_uf` = pie total que informa Buydepa (contado + financiado, normalmente 5 % + 15 %); siempre se muestra con «según información de Buydepa, sujeto a confirmación» y sin hablar de cuotas si no vienen. Entrega según `condition`: vacío = «Entrega inmediata», arrendado = «Arrendado · con renta actual» (nunca «entrega inmediata»), sin dato = «Entrega a coordinar». La ficha pública solo muestra los números del pie con `BUYDEPA_MOSTRAR_PIE_PUBLICO=true` (apagada por defecto); calculadora, cotización y bot los usan siempre. La ficha de un seminuevo muestra también estacionamientos y bodegas (solo si hay) y un mapa de OpenStreetMap con enlace a Google Maps (solo con coordenadas válidas dentro de Chile; mencionado en la Política de cookies).
- **Arriendo de los arrendados** (`app/services/renta.py`, sin migración): después de guardar la sincronización, y con el candado tomado, se consulta `GET {BUYDEPA_API_BASE_URL}/_web/apartments/{slug}` de los activos con `condition = rented` sin dato o consultados hace más de 7 días (una cada 1,5 s; respeta `Retry-After` y `X-RateLimit-*`; tras 3 fallos seguidos se detiene). Del bloque `investment` se guarda `datos_internos.renta`. Es un extra: un fallo solo deja un aviso «Arriendos» en el log. Se muestra el arriendo mensual y la rentabilidad bruta calculada (arriendo × 12 ÷ precio en UF × UF del día) en la cotización (pantalla y PDF), la evaluación (vista previa y correo), la ficha del lead en el CRM y el bot; **no** en la ficha pública. Un arriendo bajo $10.000 cuenta como sin dato y la `capRate` de Buydepa no se muestra.
- **Estados que no se reasignan en bloque** (`ESTADOS_NO_REASIGNABLES` en `app/services/clientes_datos.py`): Enviando docs, Enviar a evaluar, En evaluación, Aprobado, Cotización enviada y Compra. No cambian de ejecutivo por la carga de Excel (aunque lleven meses sin cambios), por «Repartir…» (la revisión los deja fuera y el guardado los rechaza) ni por «asignar» de varios en la Tabla (`PATCH ?masivo=1` responde 409). «Asignar ejecutivo» de a un cliente sigue libre para administración.
- **Duplicados en una carga de Excel** (`app/services/duplicados.py`, enganchado en `importar_clientes_stream`): solo administración (owner y administradores) reasigna, **solo los que llevan 7 días o más sin ningún cambio** (estado, nota de una persona, llamada, cotización, mensaje del cliente, WhatsApp enviado, asignación o creación recientes; las notas del sistema no cuentan; sin ninguna fecha no se puede comprobar y no se reasigna) y **solo si confirma la lista**: la revisión previa muestra TODA la lista (cliente, ejecutivo actual, estado, días sin cambios) con una casilla «Sí, reasignar estos N clientes» SIN marcar; la carga manda `reasignar=1` solo si se marcó (y solo si quien carga es administración). Sin confirmar, todos se quedan con su ejecutivo. Antes también se reasignaba al que seguía en «Sin contactar» o «sin conversación»: se quitó (el 2026-11-24 reasignó 118 clientes que sus ejecutivos sí trabajaban fuera del CRM). Un duplicado reasignado pasa a la persona de la carga (o al reparto, gastando cupo), vuelve a «Sin contactar» con el reloj de atención en cero, cambia de proyecto si el archivo lo trae en otro (y pierde la tipología) y deja una nota con el ejecutivo anterior. Quien NO es de administración recibe «Cliente ya asignado: solicita al administrador revisar el caso» y no se toca nada (nunca se dice de quién es). Sin cambios de esquema.
- **Codeudor** (`app/services/codeudor.py`; `GET/PUT /api/clientes/{id}/codeudor`): nombre, apellido y relación se guardan en `Prospecto.datos["codeudor"]`; el documento nuevo «Informe de deudas CMF del codeudor» (`informe_deudas_complementador`, requiere `supabase/migraciones/2026-11-24_codeudor_informe_deudas.sql`) es obligatorio junto a los otros 4. Aparecen en la vista previa y en el correo de evaluación; con complemento de renta también es documento pendiente para el bot.
  Puede marcarse como de las **Fuerzas Armadas** (`fuerza_armada`): entonces solo se le piden cédula, liquidaciones e informe CMF, y el correo de evaluación lo indica.
- **Evaluación programada** (`app/services/evaluacion_programada.py`; tabla `EvaluacionProgramada`, SQL `2026-11-24_evaluacion_programada.sql`; `GET/DELETE /api/clientes/{id}/evaluacion-programada`): al enviar la evaluación se puede elegir «Ahora», «En horario laboral» (lunes a viernes, 9:00 a 19:00, hora de Chile, sin feriados; si ya estamos dentro, sale al tiro) o una fecha y hora dentro de esa ventana. Un ciclo cada minuto (`bucle_evaluaciones`) envía las que llegaron con el mismo correo y adjuntos, a nombre de quien la programó; reclama la fila antes de enviar, una sola pendiente por cliente, si falta algo queda en «error» con nota en el cliente, y si el sistema estuvo caído más de 24 h se descarta. Sin la tabla la pantalla avisa que no está activada.
- **Ticketera** (`app/services/tickets.py`, `app/routers/tickets.py`, `frontend/js/ticketera.js`; tablas/bucket en `2026-11-24_ticketera.sql`): cualquier persona con sesión levanta un ticket (inmobiliaria, correo, descripción, ID de cliente opcional y hasta 5 pantallazos PNG/JPG/WEBP/GIF de 5 MB, comprobados por su contenido real) desde «Ticket de ayuda» en el CRM y ve el estado y la respuesta de los suyos. Solo el owner ve la bandeja en el panel de administración («Ticketera»: pendientes, en revisión, resueltos), responde y cambia el estado. Los pantallazos viven en un bucket privado y solo los ven quien levantó el ticket y el owner. Sin correos. Tope de 10 tickets por persona cada 24 horas.
- **Documentos «quitados» sin borrar** (`POST /api/clientes/{id}/documentos/{doc_id}/descartar`; columnas `Documento.descartado_en`/`descartado_por`, SQL `2026-11-26_documento_descartado.sql`): quien trabaja el cliente (ejecutivo, administración, owner) puede dejar vacío el espacio de un documento para subir otro en su lugar; el anterior NO se borra: su archivo y su registro quedan de respaldo y solo dejan de contar (no se adjuntan al correo de evaluación, no salen en el listado ni en la vista previa y el bot vuelve a considerarlos pendientes). Subir un documento del mismo tipo también deja el anterior de respaldo. El borrado definitivo (basurero) sigue siendo solo de administración y owner; administración puede ver los quitados con `GET …/documentos?descartados=1`. Sin el SQL todo funciona como antes y «Quitar» avisa que no está activado.
- **Abrir WhatsApp desde todas las vistas** (`_urlWsp`, `_botonAbrirWsp`, `_botonChatBot` en `frontend/index.html`): el botón verde «WhatsApp» abre el chat del cliente en una pestaña nueva (`api.whatsapp.com/send?phone=…`, solo dígitos y con el 56 de Chile si falta; sin teléfono válido queda apagado y nunca arma un enlace). En las tarjetas del Pipeline, al lado va el ícono de chat que abre la conversación con el bot (antes el botón «WhatsApp» hacía eso). También está en la Tabla (columna Teléfono y Acciones), Original, la ficha, el menú «⋯», la ventana de Evaluación y la bandeja de mensajes sin cliente.
- **Clasificación de los documentos que llegan por WhatsApp (2026-12-17, `clasificar_documento` en `app/services/documentos.py`):** el tipo sale de palabras del nombre del archivo; si el nombre no dice claramente qué es, queda «otro» y el CRM lo muestra como **«Sin clasificar»** para que alguien lo clasifique (regla del dueño: ante la duda no se adivina, porque un tipo equivocado cuenta como entregado un documento que no lo está). «RUT» y «empleador» ya no cuentan como cédula ni antigüedad. Las fotos sin nombre se etiquetan solo con lo que el cliente escribe (más estricto). Pendiente: revisar el comportamiento del bot con las cantidades (la regla son 6 liquidaciones) y con el paso «Docs recibidos».
- **Todos los documentos del cliente se ven en el CRM (2026-12-17, ventana «Evaluación» de `frontend/index.html`):** los espacios de la ventana muestran el documento MÁS RECIENTE de cada tipo, con «+N más» si hay otros del mismo tipo; el botón **«Ver todos los documentos recibidos (N)»** (siempre visible) abre la lista completa —con fecha, visualizar, **descargar**, cambio de tipo y quitar/eliminar— con «Sin clasificar» y «Clasificados» a la vista, y ahí aparecen también los tipos sin espacio propio (certificado RSH, carpeta tributaria, declaración de impuestos). Antes solo se veía uno por tipo y el acceso a la lista completa existía únicamente si había algún documento sin clasificar. Descargar un documento registrado sin archivo (la subida a Storage falló) responde un 404 claro. Reclasificar nunca depende del nombre del archivo. **Etiquetado por texto (2026-12-17):** a una foto sin nombre solo se le pone el tipo que el cliente escribe cuando es la ÚNICA foto sin tipo esperando; con varias fotos seguidas y una sola frase todas quedan «Sin clasificar» (una frase etiquetaba las tres fotos aunque fueran de documentos distintos). Cada foto con su frase se etiqueta como siempre. Un documento registrado **sin archivo** (`url_storage` nulo: la subida a Storage falló) se ve en naranja con «pídele al cliente que lo envíe de nuevo» y sin botones de descarga. **Subir desde el CRM nunca deja un archivo suelto (2026-12-17):** `POST /api/clientes/{id}/documentos/upload` guarda el archivo y luego crea el registro; si algo falla en medio, se DESHACE todo (se borra el archivo y, si había reemplazado a otro, ese vuelve a estar vigente). Antes quedaba el archivo sin registro y, como el CRM mostraba el error, el ejecutivo reintentaba y se acumulaban copias (49 archivos sueltos). Los ya sueltos se recuperan con `supabase/migraciones/2026-12-17_recuperar_archivos_sueltos.sql` (vista previa → recuperar → comprobar; el tipo sale del prefijo `{tipo}_{hora}_` del nombre; solo queda vigente el más nuevo de cada tipo si el cliente no tiene ya uno). Desde 2026-12-17 los archivos de WhatsApp se guardan en `documentos-clientes/{conversación}/{id de WhatsApp}_{nombre}`: antes la ruta era solo el nombre, y un segundo archivo con el mismo nombre (los informes de la CMF se llaman todos `informe_deudas_{rut}.pdf`) lo rechazaba Storage y quedaba registrado sin archivo (15 casos al 2026-12-17).
- **Lista de estados (orden del dueño, 2026-12-20):** Nuevo · Contactado · Interesado · Enviando docs · Enviar a evaluar · Cotización enviada · Contactar a futuro · En evaluación · Aprobado · Cierre ganado · Cierre perdido, y además No interesado, No califica y Rechazado. En la base las claves no cambiaron (`sin_contactar` = Nuevo, `primer_wtsp` = Contactado, `compra` = Cierre ganado; `contactar_futuro` es la única nueva; sin SQL). «Primer llamado», «Sin RSH» y «Creando RSH» ya no se ofrecen (se ven y se guardan como Contactado / Interesado: `ESTADOS_ANTIGUOS`). Como «Cotización enviada» va antes de «En evaluación», al enviar la evaluación el cliente avanza, y cotizar a quien ya está en evaluación, aprobado o ganado no lo hace retroceder. «Contactar a futuro» solo lo pone y lo quita una persona (el bot no lo mueve ni se le hace remarketing) y al elegirlo se ofrece un recordatorio. «Sin estado» ya no existe en pantalla: quien no tiene ninguno se ve como «Contactado» si ya hubo conversación y «Nuevo» si no (CRM, Excel y aviso de duplicados); la base no se cambió, y la columna heredada `estado_crm` no se usa (decisión del dueño).
- **El estado de gestión avanza con la conversación de WhatsApp** (`ESTADO_POR_PASO` y `avanzar_estado_automatico` en `app/services/clientes_datos.py`, enganchado en `actualizar_datos_prospecto`): al llegar el prospecto a `INICIO`/`ENTREGA`/`DOCUMENTACION` (pasó el filtro básico del bot) el cliente pasa a **Interesado**; al empezar a enviar documentos (`ESPERA_DOCS`), a **Enviando docs**; al enviar todos (`DOCS_RECIBIDOS`), al estado nuevo **Enviar a evaluar** (`por_evaluar`; después el envío de la evaluación lo pasa a «En evaluación», y la cotización a «Cotización enviada», como antes). Solo avanza: nunca retrocede ni pisa un estado más adelantado, uno más específico (Sin RSH, Creando RSH) ni uno cerrado, y **«Cierre perdido» nunca lo pone el sistema**. Si la base falla, la conversación sigue igual. **No califica / No interesado los pone el bot** (`CIERRE_POR_PASO` y `cerrar_por_conversacion`): cierra solo a un cliente aún abierto (sin contactar … enviar a evaluar), deja una nota «El bot lo clasificó como …» con el motivo y avisa al ejecutivo por WhatsApp; no pisa «En evaluación», «Aprobado», «Cotización enviada» ni los cerrados (ahí solo deja la nota). Si el cliente vuelve a escribir tras NO_INTERESADO se deja una nota, pero el estado no se reabre solo. Pendiente de definir: el filtro de «cumple lo básico» en proyectos sin subsidio (seminuevos): hoy el paso SUBSIDIO del bot supone que todo proyecto exige subsidio.
- **Documentos que pide el bot:** siempre cédula (2), certificado de AFP, informe de deudas y las **6 últimas liquidaciones de sueldo** (también a quien trabaja de forma independiente); según el caso se suman RSH, antigüedad laboral, carpeta tributaria y declaración de impuestos, cartola de ahorro y los del complementador (`_DOCS_BASE` / `_DOCS_CONDICIONALES` en `app/services/documentos.py`).
- **Cliente nuevo: quién lo gestiona.** Administración y owner eligen en el formulario «Dejarlo sin asignar» (por defecto) o «Asignármelo a mí» (`asignar_a_mi` en `POST /api/clientes`; si no se dice, se lo quedan, como siempre); un ejecutivo siempre se queda con lo que crea. `Cliente.asignado_en` (migración `2026-11-16_cliente_asignado_en.sql`, disparador al crear o cambiar de ejecutivo) marca desde cuándo lo gestiona su ejecutivo actual: es el inicio de la «vida» del cliente.
- **Usuarios:** cada tarjeta de la pestaña «Usuarios» trae un círculo con los días que lleva la cuenta (al pasar el mouse, la fecha; resaltado si tiene menos de 7 días) y se puede ordenar por más nuevos o más antiguos.
- **Baja de WhatsApp (todo en nuestro sistema, sin avisar a Meta):** si el cliente escribe «BAJA» (mensaje completo, sin importar mayúsculas, tildes ni signos: también «STOP», «parar», «darme de baja», «no quiero más mensajes»…), `app/services/baja_whatsapp.py` marca `Prospecto.opt_out`, le confirma UNA vez, deja una nota interna en el cliente («Pidió la baja de WhatsApp…») y desde ese momento el bot no le responde y no se le envía plantilla (`POST /api/clientes/{id}/enviar-wtsp` responde 409), cotización por WhatsApp (ni sola ni «a varios»; el correo sí sale) ni confirmaciones de archivos; sus mensajes se siguen guardando para el ejecutivo. «ALTA» la deshace y lo confirma. Se exige el mensaje entero para no confundir una frase normal con una baja. Si la base falla al comprobarlo, no se envía nada. Ojo: el bot (IA) también puede marcar `opt_out` cuando alguien dice que no quiere que lo contacten, y ahora eso también bloquea los envíos; se revierte con SQL (`update "Prospecto" set opt_out = false where telefono_e164 = '…'`). Cambió a propósito el comportamiento que antes dejaba responder a quien tenía `opt_out`.
- **Tipología y etapa del cliente = las de su proyecto.** Al crear un cliente (`POST /api/clientes`) y al editarlo (`PATCH /api/clientes/{id}`), si trae `etapa_tipologia_id` se comprueba (`validar_tipologia_de_proyecto`, `app/services/clientes_datos.py`) que ese vínculo tipología+etapa sea del proyecto del cliente —el nuevo, si lo cambia—; si no, 400 «La tipología y la etapa elegidas no son de ese proyecto». Cambiar de proyecto dejando la tipología de antes también se rechaza (hay que elegir una del proyecto nuevo o quitarla). Editar otros datos no revisa nada, aunque el dato antiguo esté mal. (Crear un vínculo nuevo con `find-or-create` ya exigía que tipología y etapa fueran del mismo proyecto.)
- **Estado de gestión: lista cerrada.** `PATCH /api/clientes/{id}` solo acepta los estados de `ESTADOS_GESTION` (`app/services/clientes_datos.py`; los mismos de `_EG_MAP` del CRM, una prueba los compara) o vacío («Sin estado»); cualquier otro valor responde 400 «Estado de gestión no válido» y no guarda nada. Los clientes que ya tengan un valor antiguo fuera de la lista se siguen viendo como «Sin estado» y se corrigen al volver a cambiarlos.
- **Tarjeta que se abre en su lugar (Pipeline):** un clic sobre una tarjeta (fuera de sus botones) la agranda en el mismo lugar —la columna se ensancha— y muestra RUT, teléfono, correo, proyecto, tipología, etapa, estado, ejecutivo, ahorro, próxima acción y la última nota, con los botones «Enviar plantilla» (si hay chatbot), «Notas», «Editar» y «Cerrar»; otro clic, «Cerrar» o Escape la cierran, y solo hay una abierta a la vez (`alternarFichaLead`, `_fichaTarjeta`). Reemplaza a la ventana «Ficha del cliente». «Enviar plantilla WhatsApp» ya no es un botón suelto de la cabecera: está dentro de cada cliente (tarjeta abierta y menú ⋯) y en la barra al marcar varios. La cabecera de Leads no trae botones.
- **Panel como contenedor (menú lateral siempre visible):** `/panel` muestra el CRM («Todos los clientes» e «Ingresar» de cada proyecto) y las herramientas (menú «Herramientas» → Simulador de crédito, Subsidio DS1) dentro de un marco (`<iframe id="marco-iframe">`) a la derecha del menú, en vez de cambiar de página. El CRM y las herramientas se cargan con `?embed=1` (el CRM esconde su cabecera; las herramientas, su propio menú; `?t=credito|ds1` elige la herramienta). Elegir una empresa o inmobiliaria del menú cierra el marco; al recargar con F5 se restaura lo que había (`sessionStorage.crm_marco`, solo direcciones del mismo sitio). Para que funcione, `/index.html` y `/herramientas.html` responden `X-Frame-Options: SAMEORIGIN` (las demás páginas siguen en `DENY`). El tema claro/oscuro del menú llega al marco por el evento `storage`; el cierre de sesión se hace en toda la ventana (`window.top`). Entrar directo a `/index.html` sigue funcionando como antes.
- **Gasto por cliente (pestaña «Gasto» del panel de administración):** suma lo que consume cada cliente en IA (Anthropic) y en mensajes de WhatsApp (Meta), por cliente, proyecto, inmobiliaria o ejecutivo y por período. Se guarda el **consumo**, no el dinero: cada respuesta del bot anota sus tokens y cada aviso de estado de Meta (que trae la categoría con la que cobra: marketing, utility, authentication o service) anota un mensaje, una sola vez por `wamid`, atribuido al cliente por el teléfono. El costo se calcula al mirar con las tarifas de la tabla `TarifaGasto` (editables en la misma pestaña; mientras no se confirmen, se usan valores de partida y se marcan «por confirmar»). Registrar nunca rompe el bot ni los envíos: si la tabla no existe, solo se anota un aviso en el log. Requiere ejecutar `supabase/migraciones/2026-11-12_gasto_uso.sql` (bloque A). La pestaña se puede ver por clientes, ejecutivos, proyectos o inmobiliarias, y trae tres gráficos hechos a mano en SVG (gasto por día —por mes si el período pasa de 92 días—, reparto Anthropic/Meta y quién gasta más); la serie viene en `serie` de `GET /api/gasto`. Rutas: `GET /api/gasto`, `PUT /api/gasto/tarifas` (solo administración). El registro parte el día en que se activa; antes no hay datos.
- **Colas** (con su cantidad): Mi día (recordatorio de hoy o vencido), Nuevos 24 h, Sin contactar (= la columna Nuevo), Seguimiento vencido, Cotizados y Todos. Las fechas se calculan con la hora de Chile y se escriben con nombres fijos
  (nunca dependen del idioma del navegador). «Próxima acción» es el recordatorio del cliente.
- Acciones en bloque (solo en Tabla): enviar plantilla, cambiar etapa, asignar ejecutivo, programar recordatorio y descartar; todas piden confirmación y hacen un `PATCH` por cliente. Plantilla, asignar y descartar solo las ve
  el administrador y el owner (igual que en Original; el servidor igual lo exige). «Cotizar» abre la ventana de cotización (sección siguiente).
- **Servidor:** `GET /api/clientes` agrega a cada cliente `tipologia_nombre`, `etapa_nombre` y `notas_n` (`app/services/clientes_vistas.py`, en lotes de 250 y de «mejor esfuerzo»: si una consulta falla, esa parte se omite y la lista
  sale igual; del texto de las notas nunca sale nada, solo el conteo). **Datos nuevos de `Cliente`** (`supabase/migraciones/2026-11-06_cliente_vistas.sql`, ya ejecutada y comprobada por el dueño: A crear, B comprobar, C revertir): `creado_en` (la base lo pone sola; los 1.856 clientes anteriores no tienen fecha y la pantalla dice «Sin fecha de creación»), `fuente` (de dónde llegó), `medio` (por qué canal se le habla), `estado_gestion_en` (lo anota un disparador cada vez que cambia el estado de gestión, venga de donde venga) y `recordatorio_nota` (la «próxima acción» del recordatorio). Listas cerradas en `app/services/clientes_datos.py` (`FUENTES`, `MEDIOS`; una prueba las compara con las de la pantalla): fuente = meta_ads, chatbot, formulario_web, referido, excel, manual, otro; medio = whatsapp, chatbot, correo, llamada, presencial. **Quién escribe cada fuente:** crear a mano en el panel → `manual` (se puede elegir otra, p. ej. «Referido»); desde el Inbox → `chatbot` (y medio `chatbot`); desde un formulario web → `formulario_web`; desde un Excel o CSV → `excel`. El medio, si no lo elige la persona, queda vacío y la pantalla muestra «WhatsApp» solo cuando ya se le envió la plantilla. «Editar cliente» manda fuente y medio **solo si la persona los cambió** (así no se pisa lo que ya había). Un valor fuera de la lista da 400 con su mensaje y no se guarda nada.
- **Recordatorio:** el campo «Próxima acción» (antes «Motivo») se guarda en `recordatorio_nota` (hasta 300 caracteres) junto con la fecha y es el mismo texto del aviso por WhatsApp; si se quita la fecha, se borra también la nota.
- **Evaluación → «En evaluación»:** al enviar con éxito el correo de evaluación (`POST /api/clientes/{id}/enviar-evaluacion`), el cliente pasa solo a «En evaluación», salvo que ya esté «Aprobado», «Cotización enviada» o «En evaluación». La respuesta trae `estado_gestion` con el estado en que quedó (nulo si no se pudo cambiar: el correo ya salió y eso no se deshace). Después, quien gestiona marca el resultado.
- Pruebas: `tests/test_vistas_frontend.py` y `tests/test_clientes_vistas.py` (pytest) y `tests/herramientas_frontend/vistas.js` (jsdom: funciones puras, dibujo, arrastrar y soltar, acciones en bloque, permisos, textos hostiles y
  comparación de «Original» contra la versión publicada). Recorridos en el navegador: `~/wtsp_capturas` con `QS_VISTAS=1`.

## Carga masiva de clientes: revisión previa y reparto entre ejecutivos
- **Una sola ventana para todo:** `frontend/js/carga_clientes.js` (`window.CargaClientes.abrir({token, esAdmin, acento, contexto, alIniciar, alFinalizar, alTerminar, enviarWhatsApp})`) la usan el panel de proyectos (`/panel`: botón «Cargar base» en la lista
  de empresas, de inmobiliarias y de proyectos) y el CRM (`index.html`: pestaña «Masivo» del modal de cliente ; ya no hay botón suelto «Importar Excel» en las vistas: se llega solo por «Nuevo cliente» → «Masivo»). Reemplazó a las dos ventanas antiguas (cada página tenía la suya). Se sirve desde `/js/` igual que el resto
  del frontend; inyecta sus propios estilos (`#cc-estilos`, claro y oscuro) y usa solo delegación de eventos (sin `onclick`), así que no necesita recompilar el CSS. Si se edita, conviene saber que el navegador puede tener la versión anterior guardada unas horas.
- **Pasos:** (1) elegir el archivo (arrastrar o clic) y el **proyecto de destino**: la lista parte con el proyecto donde está la persona («(donde estás)»), sigue con los demás y termina con «Según la columna «Proyecto» del archivo»;
  (2) **revisión sin cargar nada** (`POST /api/clientes/importar/analizar`): «Son 500 registros», cuántos se cargarían, duplicados, errores (los primeros 20) y a qué proyectos irían, más una **recomendación**
  («asignar 96 a cada una de 5 personas»); (3) **asignar**: el administrador elige entre *Repartir entre varios ejecutivos* (tabla con casilla y cantidad por persona, lo que cada una tiene hoy, «Usar la recomendación», «Repartir en partes iguales entre
  las marcadas» y «Limpiar»; el botón solo se habilita cuando lo asignado calza exacto con lo que se carga), *Todos a una sola persona* o *Dejarlos sin asignar*; (4) carga con avance en vivo (SSE) y resultado con a quién quedó asignado cada parte, el CSV de rechazados
  y, para administración, el envío de WhatsApp a los recién cargados.
- **Aviso anticipado:** más de **100 clientes para una misma persona** (`RECOMENDADO_POR_PERSONA` en `app/services/carga_clientes.py`) muestra «Una persona recibiría N clientes…» y pide marcar «Entiendo y quiero cargarlos igual». El servidor lo exige también
  (`POST /api/clientes/importar` responde **409** con el mensaje si falta `?confirmo=1`), así que ninguna pantalla vieja, copiada o automática puede saltárselo. Un ejecutivo (sin reparto) ve el mismo aviso si carga más de 100 a su nombre.
- **Servidor** (`app/routers/clientes_acciones.py`, `app/services/carga_clientes.py`): `analizar` (cualquier persona con sesión; valida el proyecto con `exigir_proyecto`; solo para administración devuelve la lista de ejecutivos con `clientes_actuales`
  —clientes no archivados— y `tiene_proyecto`, ejecutivos primero) corre la **misma** importación en modo simulación (`importar_clientes_stream(..., simular=True)`: no escribe nada). El campo de formulario `reparto` (`[{usuario_id, cantidad}]`; `usuario_id` nulo =
  sin asignar) es **solo de administración** (403 si no) y se valida: personas activas y existentes, sin repetir, hasta 100 personas, cantidades enteras ≥ 1. Los bloques se asignan **en el orden del archivo** y lo que sobre va a la última persona. Archivos de más de 15 MB: 413.
  El resumen final incluye `asignados` (persona → cantidad).
- **Un ejecutivo solo carga a sus proyectos:** con la columna «Proyecto» (por nombre), una fila que apunte a un proyecto que el ejecutivo no tiene (directo o por su inmobiliaria) se rechaza con «No tienes acceso al proyecto …», también en la revisión previa. Administración carga a cualquiera.
- **Velocidad (paquetes):** los clientes válidos se crean **de a 50 en una sola consulta** (`TAMANO_PAQUETE` en `app/services/importacion_csv.py`), no uno por uno. Si la base rechaza un paquete (la base lo deshace entero), ese paquete se reintenta **fila por fila**: falla solo la fila mala y las demás se cargan.
  Antes de reintentar se consulta qué clientes del paquete SÍ quedaron (mismo lote y teléfono): si la respuesta se perdió pero el paquete entró, no se duplica nada; si ni eso se puede confirmar, esas filas se informan como error en vez de arriesgar duplicados.
  Un teléfono repetido en el mismo archivo sigue siendo «duplicado» del primero (se cierra el paquete pendiente antes de decidir). Los errores salen ordenados por fila y llega un último avance al cerrar el último paquete.
- **Repartir clientes que ya están cargados** (solo administración): en la Tabla del CRM, con los filtros que se quiera (p. ej. el ejecutivo que quedó con todo), «Seleccionar los N de esta lista» + **«Repartir…»** abre la misma ventana de asignación (`CargaClientes.repartir({ids, …})`). Rutas: `POST /api/clientes/repartir/analizar`
  (`{ids}`: cuántos son, a quién pertenecen hoy, ejecutivos, recomendación) y `POST /api/clientes/repartir` (`{ids, reparto}`; `?confirmo=1` si una persona recibe más de 100). El reparto debe sumar exacto, se asigna en bloques seguidos en el orden de los ids, se guarda con una consulta por cada 100
  clientes y un bloque que falle no frena a los demás (`fallidos`; repetir el reparto es seguro). Hasta 20.000 clientes por vez (`app/services/reparto_existentes.py`). Solo cambia `usuario_id`.
- Pruebas: `tests/test_carga_clientes.py`, `tests/test_importacion_paquetes.py`, `tests/test_reparto_existentes.py` y `tests/test_carga_clientes_frontend.py` (pytest) y `tests/herramientas_frontend/carga.js` (jsdom: funciones puras, revisión, reparto, avisos, carga con avance, errores, textos hostiles).

## Herramientas de ejecutivos (`/herramientas.html`)
- Página con menú lateral (accesos desde `/panel` y el encabezado del CRM; cualquier persona con sesión): **Simulador de crédito hipotecario** (dividendo, pie, estacionamiento o bodega que se suma al crédito, abonos a capital «reducir plazo» o «reducir dividendo», «lo que gana el cliente») y **Subsidio DS1 tramos 2 y 3** (fórmula, tope, monto fijo de 350 UF entre 1.600 y 2.600 UF en el tramo 3, ahorro mínimo, tablas de referencia, parámetros editables).
- Los cálculos son funciones puras en `frontend/js/calculos_credito.js`, **probadas contra las planillas de referencia** (mutuo de 2.700 UF: 193 cuotas con abonos, 1.157,79 UF de intereses, 13 años y 11 meses menos…; tablas del DS1) en `tests/herramientas_frontend/calculos_credito.js`; la página en `herramientas.js` (jsdom). Son solo cálculos: nada se guarda en el servidor.
- `GET /api/uf` (cualquier persona con sesión) entrega la UF del día para completar el valor en pesos (`null` si no se pudo leer).
- Pendiente: el **estimador de comisión** (necesita los montos por plan y proyecto; ver el backlog).

## Seguimiento de ejecutivos (panel de administración, pestaña «Usuarios»)
- La pestaña muestra **una tarjeta por persona** (el botón «Nuevo usuario» y el modal de «Editar» son los de siempre), con buscador, filtro por rol y orden (nombre, necesitan atención, más leads, más sin contactar, más seguimientos vencidos, menos actividad reciente), y arriba un resumen del equipo.
- **Cifras** (`GET /api/usuarios/seguimiento`, solo administración, `app/services/seguimiento_ejecutivos.py`; se recuerdan 60 s y «Actualizar» las refresca): leads activos (sin los «No interesado» ni «Rechazado», que van aparte como `cerrados`), sin contactar, clientes que esperan respuesta, seguimientos vencidos (fecha de Chile), para hoy,
  en evaluación, cotizados, aprobados, nuevos y notas de los últimos 7 días, cotizaciones enviadas en 30 días, y cuántos clientes no tienen ejecutivo asignado. Las etapas usan **las mismas reglas del CRM** (`etapaDe` / `computeFunnelGroup`), así un número del panel y el del CRM coinciden. Etiquetas de atención (máx. 3): seguimientos vencidos, sin contactar,
  esperan respuesta, «sin entrar hace N días» y «dado de baja con N leads» (para reasignarlos).
- **Última vez en el sistema:** `Usuario.ultimo_acceso`, que se anota como mucho cada 10 minutos cuando la persona usa el sistema (`_registrar_acceso` en `app/clients/supabase_auth.py`; un fallo nunca afecta a quien entra). Requiere el SQL `supabase/migraciones/2026-11-09_usuario_ultimo_acceso.sql` (la ejecuta el dueño: A crear, B comprobar, C revertir);
  mientras no exista la columna no se intenta anotar nada y la tarjeta dice «Sin registro aún».
- Pruebas: `tests/test_seguimiento_ejecutivos.py` (pytest) y `tests/herramientas_frontend/usuarios_admin.js` (jsdom).

## Cotizar a un cliente (botón «Cotizar» del panel)
- **Qué hace:** abre una ventana con la cotización del cliente (valor de su tipología, subsidio, ahorro, pie, crédito estimado y, si se pudo leer la UF del día, los pesos aproximados), permite ver el PDF y la envía **por correo con el PDF adjunto** y/o **por WhatsApp
  (el PDF como archivo)**. Cada intento por canal queda registrado en la tabla `Cotizacion` (`supabase/migraciones/2026-11-07_cotizacion.sql`, la ejecuta el dueño: A crear, B comprobar, C revertir) con una «foto» de lo cotizado; si la tabla aún no existe el envío igual sale.
  Si al menos un canal salió bien, el cliente pasa a «Cotización enviada» y se anota la gestión de hoy.
- **Números** (`app/services/cotizacion.py`; son los mismos del correo de evaluación): **pie = ahorro + subsidio**, crédito = valor − pie (nunca menos de cero), «ahorro mínimo» del proyecto con cuánto faltaría. Sin subsidio informado o sin ahorro se calcula lo que se puede y se avisa
  en la propia cotización. Falta de tipología/etapa o de valor en UF: no se cotiza y el mensaje dice qué completar. Los pesos solo salen con la UF del día (`app/services/uf.py`); nunca se inventa. El PDF (reportlab, una hoja A4, tipografía estándar Helvetica) y el correo escapan todo texto de personas;
  lo que no cabe en esa tipografía sale como «?». Incluye un descargo (valores referenciales, sujetos a evaluación del banco y disponibilidad): **conviene que el dueño revise ese texto** (`DESCARGO` en el mismo archivo).
- **Logo:** el PDF lleva el logo de QueSubsidio (`frontend/img/logo-horizontal.png`) a la derecha de la cabecera, sin sumar altura; si el archivo faltara, el PDF sale igual sin logo.
- **WhatsApp:** Meta solo deja mandar un archivo como mensaje libre dentro de las **24 horas** desde el último mensaje del cliente. La ventana del panel lo comprueba (`Prospecto.ultimo_entrante_en`) y, fuera de plazo, deja el canal desactivado explicando por qué (si Meta igual lo rechaza con el código 131047,
  se explica igual); el mensaje enviado queda también en la conversación. Mandar una cotización a quien no ha escrito requeriría una plantilla de Meta con documento (no existe todavía).
- **Permiso:** cualquier persona con sesión (owner, administrador y ejecutivo; desde 2026-11-12 ya no hay interruptor): cada ejecutivo cotiza solo a sus propios clientes. `GET /api/usuarios/me` devuelve `puede_cotizar` y el servidor lo exige igual.
- **Rutas** (`app/routers/cotizaciones.py`): `GET /api/clientes/{id}/cotizacion` (los números ya formateados, los canales y el historial), `GET /api/clientes/{id}/cotizacion/pdf` y `POST /api/clientes/{id}/cotizar` (`{canales: ["correo","whatsapp"], correo}`; responde por canal y no deja enviar dos veces a la vez al mismo cliente).
  El correo sale desde la cuenta de quien envía (alias o correo del usuario), con su firma. Dependencias nuevas: `reportlab` y `pillow` (fijadas en `requirements.txt`).
- **Remitente de los correos:** el nombre de quien envía se codifica aparte de su dirección (`app/clients/gmail.py`): antes, con tilde («Matías Rojas»), la dirección quedaba dentro del nombre codificado y el correo salía con un remitente ilegible (afectaba también al correo de evaluación).
- Pruebas: `tests/test_cotizacion.py`, `tests/test_gmail_remitente.py`, `tests/test_vistas_frontend.py` y `tests/herramientas_frontend/vistas.js` (sección E).

- **Correos con adjuntos:** cada archivo sale con su tipo real (PDF, imagen…): el que trae el adjunto o, si falta o es genérico, el que sugiere su nombre (`_tipo_adjunto` en `app/clients/gmail.py`).

## Textos de personas dentro de botones (CRM)
- El nombre de un cliente (y cualquier texto que escriba una persona) **nunca** va pegado dentro del `onclick` (`'${esc(nombre)}'`): el navegador decodifica el atributo antes de ejecutarlo, así que un nombre como
  O'Higgins rompía los botones de la fila y uno armado a propósito (`x');código;//`) se ejecutaba. Va en un atributo `data-*` escapado y el botón lo lee: `onclick="abrirNotas(+this.dataset.id, this.dataset.nombre)"`.
  Lo protegen `tests/test_botones_sin_texto_en_onclick.py` y `tests/herramientas_frontend/nombre_botones.js` (jsdom, con nombres hostiles).

## Datos de subsidios (DS19, DS1, DS49)
- Las cifras y requisitos de `/subsidios`, de las tarjetas y preguntas frecuentes de la portada, del evaluador y de «Mi Camino» salen de fuentes oficiales
  (MINVU y ChileAtiende) leídas el **5 de noviembre de 2026**; cada tarjeta cita su enlace y esa fecha de **revisión** (las fichas de ChileAtiende no traen
  fecha propia). Si una cifra no está confirmada por una fuente oficial **no se publica** (por ejemplo, los montos del DS19, que difieren entre el folleto
  y la página del MINVU). Los montos, ahorros y topes cambian por llamado: al revisar, volver a leer cada fuente.
- El recuadro «Fechas de postulación» de `/subsidios` no publica fechas: remite a la página oficial del MINVU (decisión del dueño, para que nada venza).
- «3 subsidios que explicamos» (portada) = las tres tarjetas (DS19, DS1, DS49). Lo que dicen los bancos («suelen pedir…») es costumbre del mercado, no norma.

## Preguntas frecuentes de la portada
- Cada pregunta y su respuesta se escriben **una sola vez**, al comienzo de `frontend/home.html` (`faq_q1…5` y `faq_a1…5`), y de ahí salen tanto el texto visible como los datos estructurados
  (JSON-LD `FAQPage`): Google exige que coincidan y así no pueden separarse. Para cambiar una, editar solo su bloque `{% set %}`; una prueba compara lo visible con lo estructurado.

## Cifras de la portada
- **«personas registradas»** sale de la base: `app/services/estadisticas.py` cuenta las filas de la tabla `Cliente` (una consulta liviana que
  pide solo el total en `Content-Range`), la guarda **una hora** en memoria y, si la base falla o tarda más de 3 s, conserva el último valor
  conocido; si no hay ninguno, la portada muestra solo las otras dos cifras (nunca inventa un número). Cuenta **todos** los clientes de la tabla
  (todas las empresas y proyectos, incluidos los de prueba que haya).
- **«subsidios que explicamos»** (3: DS19, DS1 T2/T3 y DS49) está escrito en `home.html`; una prueba lo compara con las tarjetas de `/subsidios`.
  Si se agrega o quita un subsidio en el sitio, cambiar ese número.
- **«89% tasa de éxito»** lo mantuvo el dueño por decisión propia (es un dato escrito a mano).

## Funciones ocultas del sitio público (interruptores)
- `app/core/interruptores.py` reúne las funciones que el dueño decidió ocultar por ahora. Con `False` la función **no aparece en las páginas y su
  ruta de la API responde 404** (así no hay formularios ni correos que nadie pidió). El código se conserva: cambiar a `True` y desplegar la
  vuelve a mostrar. Las plantillas reciben cada valor como `mostrar_<nombre>` desde `_contexto_comun` (`app/routers/paginas.py`).
- Hoy: `CONTACTO_EMPRESAS` (sección «Para inmobiliarias» de la portada, enlace «¿Eres inmobiliaria?» y `POST /api/contacto`, que enviaba al
  correo `EMAIL_ADMIN` el aviso «[QueSubsidio] Contacto desde la landing»). La frase del formulario de contacto en `/privacidad` también
  depende de este valor. `FUNCIONALIDADES` (bloque «Funcionalidades» de la portada).
  `NEWSLETTER` (suscripción del pie de todas las páginas y del blog, y `POST /api/newsletter`; el pie pasa a tres columnas y la política deja de
  nombrarlo). **Pendiente rehacerlo**: hoy solo guardaba correos, no existe ningún envío ni baja.
- **Proyectos ocultos del sitio público:** `PROYECTOS_OCULTOS_DEL_SITIO` (hoy `("subsidios.cl", "prueba inmobiliaria")`: los de la empresa Subsidios.cl y los de prueba) saca de la vitrina de la portada, de `/viviendas`, de
  las fichas `/viviendas/{slug}` (responden 404 con noindex) y del sitemap a los proyectos cuya **inmobiliaria o empresa** tenga ese texto en el
  nombre (sin importar mayúsculas ni tildes). No desactiva nada en la base: el CRM y el asistente de WhatsApp los siguen viendo. Para cambiar la
  lista basta editar el archivo; vacía = no se oculta ninguno.

## Proyectos que cada persona puede usar
- `app/core/autorizacion.py::exigir_proyecto` aplica el mismo criterio que la lista de `GET /api/proyectos`: administrador y owner, cualquier proyecto; el ejecutivo, los que tiene asignados
  (`proyecto_ids`) o los de una inmobiliaria que tiene asignada (`inmobiliaria_ids`). Lo denegado responde 403 `No tienes acceso a ese proyecto`, y un id mal formado nunca llega a la base.
- La usan `POST /api/formulario/{token}/convertir` (el proyecto del cuerpo, que manda, o el del formulario), `POST /api/clientes`, `POST /api/clientes/importar` y su revisión `…/analizar` (el `proyecto_id` de la dirección, formato SERVIU), `PATCH /api/clientes/{id}` (solo si el
  cuerpo cambia `proyecto_id` a otro distinto del actual: dejarlo donde está o quitarlo no exige nada) y `POST /api/inbox/{id}/registrar` (el proyecto elegido o, si no, el del prospecto).
  **Falta:** la importación por CSV que resuelve el proyecto por el nombre de cada fila (sin `proyecto_id` en la dirección) todavía puede apuntar a proyectos que el ejecutivo no ve.
  Una pantalla nueva que ponga clientes en un proyecto debe usarla también (la pantalla solo le ofrece al ejecutivo los suyos, pero la API es lo que protege).

## Autorización explícita en los formularios públicos
- Los tres formularios que guardan datos de personas exigen una **casilla sin marcar de antemano**, con el enlace a `/privacidad`: el
  evaluador del paso 3 de `/` (`p3-acepta`, nombra los datos de situación económica; se pide tanto al crear la cuenta con contraseña como
  por código), el contacto de empresas de `/` (`e-acepta`) y el newsletter (pie de todas las páginas: `footerAcepta`; blog: `blogAcepta`).
  «Continuar sin guardar» no envía nada, así que no la pide.
- **El servidor también la exige** (no solo el navegador): `POST /api/formulario` pide `consentimiento: true`, `POST /api/contacto`
  `acepta_privacidad: true` y `POST /api/newsletter` `acepta: true`, y deben ser exactamente `true` (no `"true"`, `1` ni `"on"`); si no, responde
  422 sin guardar nada ni enviar correos. Cualquier formulario nuevo que llame a estas rutas debe mandar su señal (una prueba lo vigila).
- **Constancia:** tras guardar, `app/services/consentimientos.py` inserta una fila en `ConsentimientoPrivacidad` (origen, correo en
  minúsculas, token del formulario si lo hay, versión de la política `legal.VERSION_POLITICA` y fecha). Es de «mejor esfuerzo»: si la tabla
  no existe o la base falla solo deja un aviso en el log (sin el correo) y el formulario igual funciona. La constancia vive solo en la
  tabla: no se agrega a ningún correo. **La migración `supabase/migraciones/2026-11-04_consentimiento_privacidad.sql` debe ejecutarse
  antes de publicar**; si cambia el texto de la política hay que subir `VERSION_POLITICA` junto con `ACTUALIZADO`.

## CSS de Tailwind (Fase 10)
- Tailwind **3.4.17** (la versión que servía el CDN) con el CLI standalone: <https://github.com/tailwindlabs/tailwindcss/releases/tag/v3.4.17>.
  El binario **no** va en el repo. El CSS compilado **sí** (`frontend/css/sitio.css` y `frontend/css/crm.css`); Railway no compila nada.
- Regenerar: `TAILWIND_BIN=/ruta/a/tailwindcss ./tailwind/construir.sh` (configuración en `tailwind/`). El resultado es determinista.
- `sitio.css`: sitio público, login, restablecer contraseña y Mi Camino. `crm.css`: CRM, panel y admin (modo oscuro por clase).
- **Dónde se enlaza:** el `<link rel="stylesheet" href="/css/sitio.css">` va al **final del `<head>`**, después de los `<style>` de la
  página. El CDN insertaba su CSS ahí, y el «preflight» de Tailwind debe ganarle a los estilos propios de la página: con el
  enlace antes de esos estilos, las páginas cambian de tamaño y espaciado.
- Si se agregan clases de Tailwind en una página, hay que volver a compilar (el escáner lee los HTML listados en cada
  `tailwind.*.config.js`; las clases armadas por concatenación en JS no se detectan y irían en `safelist`).

## Endpoints
- `GET /webhook`: verificación de Meta (usa `hub.mode`, `hub.verify_token`, `hub.challenge`)
- `POST /webhook`: recepción de eventos; si llega un mensaje de texto, hace un echo por Graph API

## Ingesta de leads (cuando el lead llega antes de escribir)
Si tus leads llegan antes de que el usuario escriba por WhatsApp, el primer mensaje debe ser un **template** aprobado.

1) En Supabase, crea un registro en `proyectos` con:
- `codigo` (ej. `miraflores_chillan`)
- `nombre` (ej. `Condominio Miraflores`)
- `ubicacion` (ej. `Chillán`)
- `nombre_plantilla` (nombre exacto del template aprobado en Meta)
- `idioma_plantilla` (ej. `es`)

2) Llama al endpoint `/prospectos/ingesta`:
```bash
curl -X POST "http://localhost:8000/prospectos/ingesta" \
	-H "Content-Type: application/json" \
	-H "X-API-Key: TU_INGEST_API_KEY" \
	-d '{"telefono_e164":"569XXXXXXXX","nombre":"Javiera","codigo_proyecto":"miraflores_chillan"}'
```

Esto:
- upsertea el prospecto en Supabase
- envía el template usando variable `{{1}}={{nombre}}`

## ¿De dónde saco cada dato?

### `WA_VERIFY_TOKEN` (no te lo “da” Meta)
Es un token que **definís vos** (por ejemplo una cadena larga aleatoria). Cuando configurás el webhook en Meta, te pide un “Verify token”: ponés ese mismo valor ahí y en tu `.env`.

### `WA_PHONE_NUMBER_ID`
En el panel de tu App en Meta (WhatsApp Cloud API) buscá el número de WhatsApp agregado y copiá el **Phone Number ID** (no es el número de teléfono).

### `WA_ACCESS_TOKEN`
En “Getting Started” de WhatsApp Cloud API podés generar un token de prueba (corto). Para producción normalmente se usa un token más estable asociado a un System User con permisos de WhatsApp/Graph.

## Decisiones tomadas para las fases siguientes

- **Tests**: no forman parte del repositorio; se mantienen fuera de él, en la copia local del dueño.
- **Tailwind**: CLI standalone v3.4 (equivale al CDN actual). La migración a v4 es una tarea aparte.
- **Caché de usuario (Fase 2)**: TTL de 30 s, tamaño acotado e invalidación inmediata cuando el propio proceso
  cambia el rol o el estado de un usuario. Sin validación local del JWT por ahora.

## Operación: configuración, logs y salud (Fase 2a)

- **Configuración**: `app/core/config.py` (pydantic-settings). Acepta los mismos nombres de variable de siempre y
  sus alias (`SUPABASE_URL`/`SUPABASE_PROJECT_URL`/…, `WA_*`/`WHATSAPP_*`). Solo **`SUPABASE_URL` y
  `SUPABASE_SERVICE_ROLE_KEY` son obligatorias**: si faltan, el proceso no arranca y el error nombra qué falta.
  Todo lo demás es opcional: al arrancar se registra un aviso por cada módulo que queda deshabilitado.
  Al arrancar se registran los **nombres** de las variables cargadas y de las ausentes, nunca los valores.
- **Logs**: JSON, una línea por registro, a stdout (`message`, `level`, `request_id`, …). Se enmascaran tokens,
  claves, JWT, teléfonos (quedan los 4 últimos dígitos), RUT y correos (`a***@dominio.cl`); los nombres no. Cada petición lleva un `request_id`, que también
  se devuelve en la cabecera `X-Request-ID` (se respeta el que envíe el proxy si es seguro).
- **`/health`**: responde `{"status":"ok"}` sin consultar Supabase ni terceros. Railway aún no lo usa como healthcheck.
- **Horario del bot**: `HORARIO_BOT_INICIO` y `HORARIO_BOT_FIN` (enteros, hora de Chile) fijan cuándo el bot **responde
  mensajes de texto**. Por defecto `0` y `24` = 24/7. Para volver a 9–19 basta definir `HORARIO_BOT_INICIO=9` y
  `HORARIO_BOT_FIN=19` en Railway (sin tocar código). Un valor no válido (texto, fuera de rango o inicio ≥ fin) no
  tumba el servicio: se usa 24/7 y el arranque lo avisa. No afecta a los avisos a ejecutivos, que conservan sus
  horarios fijos: "primer documento" y "documentos completos" de 9 a 19, y "necesita ayuda" de 8 a 24.
- **Recuperación de mensajes sin respuesta** (`_recovery_loop`, cada 3 min): reprocesa conversaciones cuyo último
  mensaje entrante tiene entre 3 min y `RECOVERY_MAX_ANTIGUEDAD_HORAS` horas (por defecto **24**, la ventana de WhatsApp
  para mensajes libres; `0` = sin tope), los más antiguos primero y hasta 10 por ciclo. Los más antiguos se ignoran y
  quedan en el log (un aviso al arrancar y luego cada ~1 h, con id, horas y teléfono enmascarado); no se modifican en
  la base de datos.
- **Avisos a ejecutivos persistentes** (`app/services/avisos_cola.py`, variable `AVISOS_PERSISTENTES`, apagada por defecto):
  los tres avisos por WhatsApp al ejecutivo asignado («necesita ayuda», «primer documento» y «documentos completos»)
  esperan por defecto **dormidos en la memoria** hasta que abre su horario, así que un reinicio del servidor los pierde y
  dos avisos iguales esperando salen dos veces. Con `AVISOS_PERSISTENTES=true` se guardan en la tabla `AvisoEjecutivo`
  (migración en `supabase/migraciones/2026-10-31_aviso_ejecutivo.sql`, ya ejecutada) y un bucle (cada minuto, y de
  inmediato si ya es hora) los reclama con la función `reclamar_avisos` (un solo proceso por aviso), los envía, y los
  deja `enviado`, `omitido` (con su motivo: sin ejecutivo, sin celular, ya notificado…) o `error` tras 3 intentos (los
  reintentos esperan 5 y 10 min). Un aviso reclamado cuyo proceso murió vuelve a la cola a los 10 min. Para encenderlo:
  la tabla y la función deben existir; para apagarlo basta quitar la variable (vuelve a la espera en memoria). Si no se
  puede guardar un aviso, se usa la espera en memoria y queda un aviso en el log. Límite conocido: si el proceso muere
  justo después de que Meta aceptó el mensaje y antes de marcarlo `enviado`, el aviso puede salir una segunda vez.
- **Caché de usuario autenticado** (`app/core/user_cache.py`): recuerda 30 s el resultado de verificar un token
  (`USER_CACHE_TTL_SEGUNDOS`, `0` = desactivada; `USER_CACHE_MAX_ENTRADAS`, 1000 por defecto) para no repetir en cada
  petición los 2 viajes a Supabase. La clave es el hash del token (el token no se guarda), solo se guardan los campos
  necesarios del perfil y solo las consultas exitosas. Cuando este proceso cambia a un usuario (rol, estado, nombre,
  contraseña) la entrada se borra al instante. **Límite conocido:** un cambio hecho fuera del proceso (panel de Supabase,
  otra réplica) o un token revocado puede seguir aceptándose hasta 30 s. El JWT no se valida localmente.
- **Errores** (`app/core/errors.py`): los mensajes de negocio (`AppError` o `ValueError` capturado en un endpoint, p. ej.
  "El campo Ahorro (UF) es requerido") llegan tal cual al navegador, en texto plano y con el mismo código de estado de
  siempre. Cualquier otro error (Supabase, Meta, Gmail, bugs) devuelve **`Ocurrió un error. Código: A1B2C3`**: el detalle
  completo (estado y cuerpo del error remoto, traza) queda solo en el log, con ese código en el campo `error_code` y el
  `request_id` de la petición. Para investigar un reporte: buscar el código en los logs de Railway (`@error_code:A1B2C3`
  o el texto del código). Un error que ningún endpoint capturó también devuelve el mensaje genérico (y `X-Request-ID`).
  `EXPOSE_ERROR_DETAIL=true` (apagada por defecto, **solo para desarrollo**) agrega el detalle a la respuesta; el arranque
  avisa si está activa. Los `except` que antes tragaban el error en silencio ahora lo registran con contexto y código.
  **Excepción (envío de correos por Gmail):** si Google rechaza el envío por un motivo de configuración que se puede corregir (la dirección no es un usuario de Google Workspace o es un alias, falta la delegación de dominio, Gmail sin habilitar, adjuntos muy pesados, cuota), la persona ve la causa con la dirección afectada (`No se pudo enviar el correo desde …`, estado 502) y el detalle de Google queda en el log; el resto de los errores de Gmail siguen siendo genéricos (`app/clients/gmail.py`).
- **Firma del webhook de WhatsApp** (`app/core/webhook_signature.py`): Meta firma cada mensaje con el *App Secret* de la
  app (cabecera `X-Hub-Signature-256`). Sin `WA_APP_SECRET` no se comprueba nada y el arranque lo avisa. Con
  `WA_APP_SECRET` definido, cada POST se registra en el log como `Webhook: firma válida` / `firma invalida` / `firma
  ausente` (campo `firma_webhook`) y **no se rechaza nada** (modo vigilar). Con `WA_SIGNATURE_ENFORCE=true` se rechazan (403)
  los mensajes sin firma válida; si falta `WA_APP_SECRET` no se rechaza nada y el arranque lo marca como error. Dónde
  sacar el secreto: developers.facebook.com → tu app → Configuración de la app → Básica → Clave secreta de la app.
- **Webhook de WhatsApp: lote y duplicados.** Se procesan todos los mensajes y estados de cada POST de Meta (los mensajes
  de un mismo número, en orden y respondiendo solo al último). Un mensaje repetido se ignora primero por memoria (últimos
  500) y, de forma durable, por un **índice único en la base** que hay que crear a mano en Supabase (si no existe, el
  sistema funciona igual pero solo con la memoria):
  `CREATE UNIQUE INDEX IF NOT EXISTS mensaje_wa_id_mensaje_uniq ON public."Mensaje" (wa_id_mensaje);`
  Para revertirlo: `DROP INDEX IF EXISTS public.mensaje_wa_id_mensaje_uniq;`. Los archivos se deduplican por
  `Documento.wa_media_id`. El aviso "WA status … sin cliente" es informativo salvo que el envío haya fallado.
- **HTTP saliente**: un único cliente `httpx` compartido (`app/core/http.py`) con timeouts explícitos. Solo los GET a
  Supabase se reintentan (máx. 2); nada hacia Meta ni Gmail. Anthropic tiene su propio cliente (`app/core/llm.py`):
  timeout por intento (5 s de conexión + 35 s de lectura), los 2 reintentos por defecto del SDK y un presupuesto
  total de 125 s por respuesta (al agotarse se registra un warning con el `request_id`; cada respuesta registra su duración). Con el debounce de 30 s (`BOT_REPLY_DELAY`) suma 155 s, por debajo de los 180 s tras
  los que `_recovery_loop` reprocesa un mensaje pendiente; si se sube `BOT_REPLY_DELAY` por encima de 55 s el
  arranque lo avisa (riesgo de responder dos veces).
