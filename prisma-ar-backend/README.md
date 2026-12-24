# Prisma AR — backend

## Validación de feeds RSS/Atom

El validador consulta las fuentes registradas en `public.source_feeds`.

Desde esta carpeta, con el entorno virtual activado o usando su ejecutable:

```powershell
.\.venv\Scripts\python.exe validate_feeds.py
```

La ejecución predeterminada es una simulación: descarga y analiza los feeds, pero no modifica Supabase.

Para guardar los resultados y activar únicamente los feeds que respondan con HTTP 200, tengan formato RSS/Atom reconocible y contengan al menos una entrada:

```powershell
.\.venv\Scripts\python.exe validate_feeds.py --apply
```

Antes de usar `--apply`, ejecutar una vez el SQL de permisos ubicado en
`sql/20261224_feed_validation_permissions.sql` desde Supabase SQL Editor.

Los feeds sin entradas quedan en estado `pending` y desactivados. Los bloqueos HTTP 403/429 quedan como `blocked`. Los feeds que no se puedan descargar o interpretar quedan como `failed`.

El proceso tiene timeout de 20 segundos y límite de respuesta de 5 MB por feed.

## Recolección RSS

El recolector trabaja únicamente con feeds `is_active=true` y
`verification_status=verified`. No descarga el cuerpo completo de las notas ni
utiliza IA.

Primero ejecutar una simulación que descarga y cuenta entradas, sin escribir
ningún dato en Supabase:

```powershell
.\\.venv\\Scripts\\python.exe collect_rss.py --dry-run
```

Si la simulación es correcta, ejecutar la recolección real:

```powershell
.\\.venv\\Scripts\\python.exe collect_rss.py
```

Por defecto procesa hasta 100 entradas por feed. Se puede cambiar el límite
con `--limit 50`, por ejemplo (máximo 500).

La ejecución real registra `collection_runs` y `source_fetches`, guarda
artículos en `articles`, sus versiones en `article_versions` y sus URLs
en `article_sources`. Repetir una ejecución no vuelve a crear un artículo
cuando coincide el medio y la URL canónica. Si cambian título, resumen o autor,
se agrega una nueva versión.

Ejecutar una sola recolección a la vez. La automatización programada y la
agrupación temática se incorporarán en etapas posteriores.
