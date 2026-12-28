-- Prisma AR: clasificación editorial de artículos.
-- Ejecutar una sola vez desde Supabase SQL Editor.
-- La tabla conserva el historial: una nueva clasificación no borra la anterior.

CREATE TABLE IF NOT EXISTS public.article_classifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id uuid NOT NULL
        REFERENCES public.articles(id) ON DELETE CASCADE,
    article_version_id uuid NOT NULL
        REFERENCES public.article_versions(id) ON DELETE CASCADE,

    relevance_status text NOT NULL,
    content_type text NOT NULL,
    category_id smallint NULL
        REFERENCES public.categories(id) ON DELETE RESTRICT,

    rationale text NOT NULL,
    confidence numeric(4,3) NULL,
    review_note text NULL,

    classifier_provider text NOT NULL DEFAULT 'manual',
    classifier_model text NULL,
    prompt_version text NOT NULL DEFAULT 'editorial-v1',

    is_current boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT article_classifications_relevance_check
        CHECK (relevance_status IN ('relevant', 'not_relevant', 'needs_review')),

    CONSTRAINT article_classifications_content_type_check
        CHECK (content_type IN (
            'news',
            'analysis',
            'opinion_only',
            'service',
            'entertainment',
            'sports',
            'culture',
            'other'
        )),

    CONSTRAINT article_classifications_confidence_check
        CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),

    CONSTRAINT article_classifications_category_check
        CHECK (
            (relevance_status = 'relevant' AND category_id IS NOT NULL)
            OR
            (relevance_status <> 'relevant' AND category_id IS NULL)
        ),

    CONSTRAINT article_classifications_opinion_check
        CHECK (
            relevance_status <> 'relevant'
            OR content_type <> 'opinion_only'
        )
);

-- Una sola clasificación vigente por artículo. Las anteriores se conservan.
CREATE UNIQUE INDEX IF NOT EXISTS
    article_classifications_one_current_per_article
ON public.article_classifications(article_id)
WHERE is_current = true;

CREATE INDEX IF NOT EXISTS
    article_classifications_status_created_idx
ON public.article_classifications(relevance_status, created_at DESC);

CREATE INDEX IF NOT EXISTS
    article_classifications_category_created_idx
ON public.article_classifications(category_id, created_at DESC)
WHERE relevance_status = 'relevant';

CREATE INDEX IF NOT EXISTS
    article_classifications_article_history_idx
ON public.article_classifications(article_id, created_at DESC);

COMMENT ON TABLE public.article_classifications IS
    'Historial de clasificación editorial de Prisma AR. No modifica ni elimina artículos originales.';

COMMENT ON COLUMN public.article_classifications.relevance_status IS
    'relevant: entra al flujo editorial; not_relevant: fuera del alcance; needs_review: requiere revisión.';

COMMENT ON COLUMN public.article_classifications.content_type IS
    'Tipo de contenido. opinion_only se excluye del flujo informativo; analysis se admite si analiza un acontecimiento.';

COMMENT ON COLUMN public.article_classifications.category_id IS
    'Categoría principal: Política, Economía o Sociedad. Solo se completa para artículos relevantes.';

-- El backend utiliza service_role y no necesita permisos de borrado.
GRANT USAGE ON SCHEMA public TO service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE
    public.article_classifications
TO service_role;

-- Verificación posterior a ejecutar el SQL:
-- SELECT column_name, data_type, is_nullable
-- FROM information_schema.columns
-- WHERE table_schema = 'public'
--   AND table_name = 'article_classifications'
-- ORDER BY ordinal_position;
--
-- SELECT indexname, indexdef
-- FROM pg_indexes
-- WHERE schemaname = 'public'
--   AND tablename = 'article_classifications'
-- ORDER BY indexname;
