-- Permisos mínimos para guardar los resultados de validación de feeds.
-- Ejecutar una sola vez en Supabase SQL Editor.
GRANT UPDATE (
    verification_status,
    is_active,
    last_verified_at,
    last_http_status,
    last_error
) ON TABLE public.source_feeds TO service_role;
