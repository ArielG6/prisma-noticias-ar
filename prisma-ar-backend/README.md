# Prisma AR — backend

## Validación de feeds RSS/Atom

El validador consulta las fuentes registradas en `public.source_feeds`.

Desde esta carpeta:

```powershell
.\.venv\Scripts\python.exe validate_feeds.py
```

La ejecución predeterminada es una simulación. Para guardar resultados y activar únicamente los feeds válidos:

```powershell
.\.venv\Scripts\python.exe validate_feeds.py --apply
```

Antes de usar `--apply`, ejecutar `sql/20261224_feed_validation_permissions.sql` desde Supabase SQL Editor.

## Recolección RSS

El recolector trabaja con feeds activos y verificados. No descarga el cuerpo completo de las notas ni utiliza IA.

```powershell
.\.venv\Scripts\python.exe collect_rss.py --dry-run
.\.venv\Scripts\python.exe collect_rss.py
```

Por defecto procesa hasta 100 entradas por feed (máximo 500). La ejecución real registra `collection_runs` y `source_fetches`, guarda artículos, versiones y URLs. Ejecutar una sola recolección a la vez.

## Clasificación editorial

La clasificación ocurre antes de agrupar artículos en acontecimientos. Prisma cubre Política, Economía y Sociedad de Argentina; los hechos internacionales solo entran si tienen conexión o consecuencias concretas para el país.

Se admiten noticias y análisis periodísticos vinculados a acontecimientos concretos. Se excluyen los artículos exclusivamente de opinión, editoriales, columnas de opinión y contenidos independientes de entretenimiento, cultura y deportes. Una noticia no se excluye por incluir declaraciones, críticas o interpretaciones. Los casos dudosos quedan en `needs_review`.

### Preparación de Supabase

Ejecutar una vez, en este orden, desde Supabase SQL Editor:

1. `sql/20261228_article_classifications.sql` (tabla e índices).
2. `sql/20261228_classification_batch_functions.sql` (RPC de lectura, escritura por lotes y control diario de llamadas).

La segunda migración crea:
- `prisma_get_classification_backlog(limit)`: devuelve la última versión de artículos activos que no tiene clasificación vigente para esa versión, en una sola consulta.
- `prisma_save_article_classifications(items)`: guarda un lote en una transacción y conserva las decisiones anteriores como historial.
- `prisma_reserve_classification_calls(requested, daily_limit)`: reserva llamadas de forma atómica en un contador diario UTC para impedir que varias ejecuciones superen el tope configurado.

La lectura no trae artículos ya clasificados para su versión actual. Si aparece una nueva versión, vuelve a quedar pendiente. Las migraciones no clasifican ni modifican los artículos existentes.

### Configuración del proveedor

En `prisma-ar-backend/.env`, completar localmente:

- `GEMINI_API_KEY`: clave de Google AI Studio.
- `GEMINI_MODEL`: identificador exacto de un modelo que figure habilitado para tu proyecto.

No se fija una cuota gratuita en el código: los límites efectivos dependen del proyecto y modelo, y deben consultarse en AI Studio. La clave nunca debe subirse a GitHub.

### Ejecución segura y límites

Primero sincronizar la rama y ejecutar:

```powershell
.\.venv\Scripts\python.exe classify_articles.py --dry-run
```

Este modo hace una única lectura RPC del backlog y muestra una muestra. No llama al modelo ni escribe en Supabase.

Para probar una única llamada de IA sin guardar resultados:

```powershell
.\.venv\Scripts\python.exe classify_articles.py --preview-model
```

Solo después de revisar esa salida, ejecutar una aplicación controlada:

```powershell
.\.venv\Scripts\python.exe classify_articles.py --apply --limit 20 --batch-size 10 --max-model-calls 2
```

Parámetros:
- `--limit`: máximo de artículos leídos del backlog (40 por defecto, máximo 500).
- `--batch-size`: artículos por llamada al modelo (10 por defecto, máximo 25).
- `--max-model-calls`: máximo de llamadas en una ejecución (2 por defecto, máximo 20).
- `--daily-call-limit`: máximo acumulado de llamadas reservadas por día UTC (2 por defecto, máximo 100). El contador es persistente en Supabase y compartido entre ejecuciones.
- `--preview-model`: exactamente un lote y cero escrituras.
- `--apply`: clasifica y persiste cada lote mediante una RPC transaccional.

La simulación no consume cuota de IA. El modo de vista previa consume una llamada y la reserva en el contador diario, pero no guarda clasificaciones. Las llamadas se reservan antes de invocar al proveedor; si una ejecución falla, la reserva no se libera y se mantiene el límite de forma conservadora. Ante HTTP 429 el proceso se detiene sin reintentos automáticos. La confianza inferior a 0,70 pasa a `needs_review`; el modelo nunca determina orientación ideológica. No ejecutar dos clasificadores simultáneamente.

El clasificador utiliza HTTP directo y `requests`; no necesita el paquete `google-genai`.
