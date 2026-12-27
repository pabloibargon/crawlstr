# Crawlstr

Crawlstr recorre sitios web y guarda sus fichas en PostgreSQL. Si buscas convocatorias de financiación, por ejemplo, puedes describir qué cuenta como convocatoria y excluir noticias o ayudas ya concedidas. Crawlstr busca el listado, sigue la paginación y recoge el texto de cada ficha y de sus documentos.

## Primer rastreo

Necesitas Python 3.11 o posterior, [uv](https://docs.astral.sh/uv/), un servidor de decisión compatible con SystemOne con el modelo `d1:2b` y Ollama para los vectores y la generación de texto. Por defecto, Crawlstr se conecta a la base `grants` en `127.0.0.1:5432`. El usuario de PostgreSQL 17 necesita permisos para crear tablas y habilitar pgvector si aún no está instalado.

```sh
uv sync
uv run playwright install chromium
ollama pull embeddinggemma
ollama pull lfm3
```

En Linux, si faltan bibliotecas del navegador, puedes instalar Chromium con `uv run playwright install --with-deps chromium`.

Guarda este ejemplo como `config.yml` y sustituye `agent.start_url` por la dirección del portal que quieras explorar. La descripción orienta la búsqueda y `record_definition` ayuda a distinguir una ficha individual de otros contenidos.

```yaml
llm:
  base_url: http://localhost:11434/v1
  model: d1:2b
agent:
  start_url: https://example.com/opportunities
  description: funding opportunities
  record_definition: An individual opportunity to apply for funding.
  record_exclusions: [Already funded projects, News articles]
  extraction: [Eligibility criteria]
browser:
  action_interval_seconds: 3.0
  max_retry_after_seconds: 60.0
  global_timeout: 30000
```

Desde el directorio de Crawlstr, inicia el rastreo con el archivo que acabas de crear. Si utilizas otra base de datos, la variable `CRAWLSTR_POSTGRES_DSN` tiene prioridad sobre `postgres.dsn`.

```sh
PYTHONPATH=src uv run python -m crawlstr config.yml
```

## Qué recoge Crawlstr

Crawlstr usa Playwright y la representación de accesibilidad de la página para localizar grupos de fichas. El modelo de decisión examina una muestra. Cuando el navegador puede volver a localizar las mismas fichas en el mismo orden, Crawlstr reutiliza ese patrón para recorrer el listado.

Cada resumen recibe un vector para la búsqueda semántica. Crawlstr divide las secciones HTML y los documentos PDF y DOCX en fragmentos solapados, conserva los números de página de los PDF e identifica documentos duplicados por su huella SHA-256. Los vectores de un catálogo deben compartir modelo y dimensiones para que las comparaciones tengan sentido.

Al terminar el rastreo, Ollama y GLiNER identifican campos propios de cada fuente. En `records.metadata` puedes consultar los valores y sus posiciones en el resumen. Un campo sin valor aparece como `null`. Al actualizar una ficha, sus metadatos quedan vacíos hasta la siguiente extracción.

Con `agent.extraction` también puedes pedir información concreta. En el ejemplo, `Eligibility criteria` reúne pasajes sobre los requisitos de participación que aparecen en el resumen, la ficha o los documentos enlazados.

## Opciones de configuración

Los [valores predeterminados](src/crawlstr/config.py) se aplican a las opciones que omitas en el YAML.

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

## Servicios externos

Para usar SystemOne de Liquid, configura `llm.base_url` con `https://api.liquid.ai/decisions/v1`, `llm.model` con `d1.2` y `llm.api_key_env` con `LIQUID_API_KEY`. La clave se lee de esa variable de entorno. Puedes seguir usando modelos locales para los vectores y la extracción de campos.

Para generar los vectores con Cloudflare Workers AI, sustituye `<account_id>` por el identificador de tu cuenta y guarda el token en la variable de entorno `CLOUDFLARE_API_TOKEN`.

```yaml
embedding:
  base_url: https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1
  model: "@cf/baai/bge-base-en-v1.5"
  dimensions: 768
  api_key_env: CLOUDFLARE_API_TOKEN
```

## Pruebas unitarias

Para comprobar cómo Crawlstr divide el texto y lee los documentos PDF y DOCX, ejecuta este comando desde el directorio del proyecto.

```sh
uv run poe test tests/test_content.py
```
