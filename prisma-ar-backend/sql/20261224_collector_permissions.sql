-- Prisma AR: permisos mínimos para la primera recolección RSS.
-- Ejecutar una sola vez desde Supabase SQL Editor.
-- No concede DELETE ni TRUNCATE al backend.

GRANT USAGE ON SCHEMA public TO service_role;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.collection_runs,
    public.source_fetches,
    public.articles,
    public.article_sources
TO service_role;

GRANT SELECT, INSERT ON TABLE
    public.article_versions
TO service_role;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.source_feeds
TO service_role;

-- La recolección no necesita borrar registros ni alterar el catálogo de medios
-- o categorías. Los permisos existentes de anon/authenticated se auditarán
-- en una etapa separada antes de modificar políticas o privilegios públicos.
