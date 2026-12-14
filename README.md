# Agente de navegador

Agente de navegador síncrono en Python que descubre colecciones de registros mediante un modelo de decisión local e instantáneas de accesibilidad de Playwright. El paquete también compila localizadores de colecciones y descubre y reproduce la paginación.

## Preparación

Se necesitan Python 3.11 o posterior, [uv](https://docs.astral.sh/uv/), un servidor de decisión local configurado para el modelo `d1:2b` y el punto de acceso SystemOne, y un servidor Ollama con `embeddinggemma`. La base de datos predeterminada es `grants`, en un servidor PostgreSQL 17 local con pgvector disponible en `127.0.0.1:5432`.

```sh
uv sync
uv run playwright install chromium
ollama pull embeddinggemma
PYTHONPATH=src uv run python -m crawlstr path/to/config.yml
```

En Linux, utiliza `uv run playwright install --with-deps chromium` si faltan bibliotecas del navegador. El programa crea las tablas y escribe en PostgreSQL cada registro emitido. Define `CRAWLSTR_POSTGRES_DSN` para sustituir el DSN del archivo de configuración. El rol de la base de datos necesita permiso para crear las tablas y habilitar la extensión vector si aún no está instalada.

## Pruebas y calidad

Ejecuta `uv run --locked poe check` desde la raíz de Crawlstr para comprobar las reglas de Ruff, el formato, los tipos con ty y las pruebas con pytest. Cada paso también está disponible por separado mediante `uv run poe lint`, `uv run poe format-check`, `uv run poe typecheck` y `uv run poe test`. Utiliza `uv run poe format` para aplicar el formato.

Las pruebas utilizan páginas HTML locales y ejemplos de convocatorias públicas. Los casos que necesitan servicios externos se omiten cuando falta la dependencia. Instala Chromium con `uv run playwright install chromium`. Puedes seleccionar el modelo de decisión mediante `CRAWLSTR_TEST_MODEL` y la base PostgreSQL con pgvector mediante `CRAWLSTR_TEST_DSN`. Las pruebas de almacenamiento revierten la transacción al terminar.

## Arquitectura

```text
src/crawlstr/
    __main__.py                  punto de entrada para rastreo y base de datos
    agents/navigation.py         selección de acciones, historial y límite de pasos
    agents/cookies.py            consentimiento de cookies
    agents/records.py            selección y validación de grupos de registros
    agents/pagination.py         descubrimiento y reproducción de la página siguiente
    browser/session.py           ciclo de vida de Playwright, pausas y estabilización del DOM
    browser/aria.py              análisis de instantáneas y resolución de localizadores
    browser/render.py            vistas ARIA acotadas
    browser/collection.py        compilación de grupos ARIA en localizadores reutilizables
    ai/decision.py               cliente HTTP de decisión y recuento de tokens
    ai/generation.py             generación de JSON estructurado mediante Ollama
    records/schema_discovery.py  instrucciones de campos, descubrimiento y extracción
    records/                     ingesta, almacenamiento y enriquecimiento de registros
    records/documents.py         extracción de texto de páginas PDF y documentos DOCX
    records/ingestion.py         ingesta de resúmenes, fichas y documentos
    records/postgres.py          escritura de registros y lectura jerárquica
    records/pages.py             secciones HTML de las fichas y referencias a documentos
    records/metadata.py          descubrimiento y persistencia de metadatos
    records/evidence.py          extracción, compresión y filtrado de evidencias
```

`NavigationAgent.loop()` comprueba si existe un resultado antes de seleccionar una acción y registra cada intento y su resultado. El descubrimiento de registros agrupa elementos ARIA hermanos y utiliza el modelo de decisión para validar una muestra del grupo.

La compilación de la colección recibe la instantánea ARIA original y los elementos seleccionados. Solo acepta un localizador cuando recupera los miembros originales en el mismo orden. `PaginationAgent` recibe el localizador compilado de la colección y puede devolver un recorrido que reproduce la acción aprendida para avanzar a la página siguiente en la misma sesión del navegador.

## Configuración

Proporciona un archivo YAML como argumento de ruta del comando. Los valores predeterminados están en `src/crawlstr/config.py`. Por ejemplo:

```yaml
llm:
  base_url: http://localhost:11434/v1
  model: d1:2b
agent:
  start_url: https://example.com/opportunities
  description: funding opportunities
  record_definition: An individual opportunity to apply for funding.
  record_exclusions: []
browser:
  action_interval_seconds: 3.0
  max_retry_after_seconds: 60.0
  global_timeout: 30000
```

| Parámetro | Función |
| --- | --- |
| `llm.base_url`, `llm.model` | Dirección del servidor de decisión y nombre del modelo |
| `llm.api_key_env` | Variable de entorno opcional que contiene la clave bearer de la API de decisión |
| `llm.timeout` | Tiempo máximo de espera de solicitudes HTTP, en segundos |
| `agent.start_url` | Sitio web de inicio |
| `agent.description` | Tipo de información buscada |
| `agent.extraction` | Propiedades de metadatos que se extraen del contenido de los registros |
| `agent.record_definition`, `agent.record_exclusions` | Criterios semánticos de aceptación |
| `agent.search_queries` | Consultas que puede enviar el agente de navegación |
| `agent.max_steps` | Límite de pasos para el descubrimiento de cookies o de la página siguiente |
| `agent.max_navigation_steps` | Límite de pasos de navegación antes de encontrar un listado |
| `browser.action_interval_seconds` | Intervalo mínimo entre interacciones con el navegador |
| `browser.global_timeout` | Tiempo máximo de espera del navegador, en milisegundos |
| `postgres.dsn` | Cadena de conexión a PostgreSQL |
| `embedding.base_url`, `embedding.model` | Punto de acceso y modelo de representaciones vectoriales, Ollama por defecto |
| `generation.model`, `generation.timeout`, `generation.context` | Modelo de generación Ollama, tiempo máximo en segundos y longitud del contexto en tokens |
| `generation.base_url` | Por defecto usa `embedding.base_url` para representaciones de Ollama y, en otro caso, `http://localhost:11434`. Para el descubrimiento tiene prioridad `OLLAMA_HOST`. |
| `discovery.model` | Punto de control GLiNER para extraer metadatos |
| `discovery.discovery_records`, `discovery.development_records`, `discovery.seed` | Tamaños de las muestras para el esquema y semilla aleatoria |
| `discovery.min_discovery`, `discovery.min_support`, `discovery.max_constancy`, `discovery.max_redundancy`, `discovery.span_iou` | Umbrales de selección de campos |
| `discovery.threshold`, `discovery.label_batch_size` | Umbral de confianza GLiNER y tamaño del lote de etiquetas. El valor 0 usa todas las etiquetas. |
| `embedding.dimensions` | Dimensión de los vectores utilizados por pgvector |
| `chunking.size`, `chunking.overlap` | Longitud y solapamiento de los fragmentos en caracteres |
| `logging.level` | Nivel de registro de la aplicación |

Para la API SystemOne alojada de Liquid, establece `llm.base_url` en `https://api.liquid.ai/decisions/v1`, `llm.model` en `d1.2` y `llm.api_key_env` en `LIQUID_API_KEY`. Exporta la clave en esa variable de entorno antes de iniciar la aplicación. Las solicitudes al servicio alojado utilizan la estimación conservadora de bytes existente para los límites del historial. Las representaciones y el descubrimiento de la ontología se configuran por separado.

Para Cloudflare Workers AI, sustituye la configuración de representaciones siguiente por el identificador de tu cuenta en la dirección y exporta el token como `CLOUDFLARE_API_TOKEN`. La opción `embedding.api_key_env` selecciona la API de representaciones compatible con OpenAI.

```yaml
embedding:
  base_url: https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1
  model: "@cf/baai/bge-base-en-v1.5"
  dimensions: 768
  api_key_env: CLOUDFLARE_API_TOKEN
```

Cada resumen del listado recibe una representación vectorial. Las secciones de las fichas y el texto de los documentos se dividen en fragmentos solapados y se conservan los números de página de los PDF. Los documentos se deduplican mediante su huella SHA-256. Si cambias el modelo de representaciones, reconstruye todos los vectores para que los almacenados compartan modelo y dimensiones.

## Criterios de mantenimiento

- Mantén las instrucciones de cada modelo en el agente que las utiliza. Evita nombres de sitios y reglas de dominio en la implementación del navegador. Configura la definición de registro y las consultas de búsqueda.
- Conserva las comprobaciones de pertenencia del localizador, identidad estable y transición durante las refactorizaciones. Un clic correcto no demuestra por sí solo que la paginación haya avanzado.
- Mantén el localizador compilado como localizador de Playwright. El navegador puede resolverlo en un documento nuevo.
- Mantén los scripts DOM en `browser/js/` y ejecuta las lecturas mediante su evaluador compartido.
- Prefiere cambios pequeños y concretos. Utiliza registros de depuración y listados realistas para distinguir fallos de descubrimiento, interacción con el navegador y compilación.

Después del rastreo, el proceso de ontología descubre campos específicos de cada fuente a partir de los resúmenes y completa `records.metadata` mediante Ollama y GLiNER en CPU. El objeto JSON, que admite el valor nulo, relaciona nombres de campos con listas de valores y sus posiciones en el resumen, o con null cuando no se ha encontrado un campo. Al actualizar un registro se borran sus metadatos hasta que vuelva a ejecutarse la extracción. Antes de actualizar la fuente en una transacción, el proceso comprueba que los resúmenes no hayan cambiado durante la extracción.

Configura `agent.extraction` en `config.yml` con nombres de entidades como `Eligibility conditions` para extraer evidencias en los metadatos bajo esos nombres. La extracción utiliza los modelos de decisión y de representaciones configurados e incluye evidencias del resumen, la ficha y los documentos enlazados.

## Evaluación de la memoria

Los bancos de evaluación y sus resultados se mantienen en el repositorio principal, dentro de `evaluation/crawlstr/benchmark/`. Consulta allí las instrucciones de ejecución.
