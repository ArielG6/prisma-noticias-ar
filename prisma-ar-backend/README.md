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
