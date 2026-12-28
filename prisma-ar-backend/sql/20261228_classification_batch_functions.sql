-- Prisma AR: operaciones por lote para clasificación editorial.
-- Ejecutar una sola vez en Supabase SQL Editor.
-- No clasifica artículos ni modifica datos existentes al instalarse.

-- Devuelve la última versión de cada artículo activo que aún no tenga
-- clasificación vigente para esa misma versión.
CREATE OR REPLACE FUNCTION public.prisma_get_classification_backlog(p_limit integer DEFAULT 100)
RETURNS TABLE (
    article_id uuid,
    article_version_id uuid,
    title text,
    summary text,
    published_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
    WITH latest_versions AS (
        SELECT DISTINCT ON (av.article_id)
            av.article_id,
            av.id AS article_version_id,
            av.title,
            av.summary,
            av.published_at
        FROM public.article_versions av
        JOIN public.articles a ON a.id = av.article_id
        WHERE a.status = 'active'
        ORDER BY av.article_id, av.version_no DESC, av.created_at DESC
    )
    SELECT
        lv.article_id,
        lv.article_version_id,
        lv.title,
        lv.summary,
        lv.published_at
    FROM latest_versions lv
    WHERE NOT EXISTS (
        SELECT 1
        FROM public.article_classifications ac
        WHERE ac.article_id = lv.article_id
          AND ac.article_version_id = lv.article_version_id
          AND ac.is_current = true
    )
    ORDER BY lv.published_at DESC NULLS LAST, lv.article_id
    LIMIT GREATEST(1, LEAST(COALESCE(p_limit, 100), 500));
$$;

-- Guarda un lote de clasificaciones en una única transacción/RPC.
-- Las clasificaciones anteriores se conservan como historial.
CREATE OR REPLACE FUNCTION public.prisma_save_article_classifications(p_items jsonb)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public
AS $$
DECLARE
    inserted_count integer := 0;
    item_count integer := 0;
BEGIN
    IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' THEN
        RAISE EXCEPTION 'p_items debe ser un array JSON';
    END IF;

    SELECT count(*) INTO item_count
    FROM jsonb_to_recordset(p_items) AS x(
        article_id uuid,
        article_version_id uuid,
        relevance_status text,
        content_type text,
        category_id smallint,
        rationale text,
        confidence numeric,
        review_note text,
        classifier_provider text,
        classifier_model text,
        prompt_version text
    );

    IF item_count = 0 THEN
        RETURN 0;
    END IF;

    IF item_count > 100 THEN
        RAISE EXCEPTION 'El lote no puede superar 100 clasificaciones';
    END IF;

    -- Evita dos clasificaciones vigentes para un mismo artículo en el lote.
    IF (
        SELECT count(DISTINCT x.article_id)
        FROM jsonb_to_recordset(p_items) AS x(article_id uuid)
    ) <> item_count THEN
        RAISE EXCEPTION 'El lote contiene artículos repetidos';
    END IF;

    -- Solo se acepta la versión más reciente y perteneciente al artículo.
    -- Evita guardar una clasificación obsoleta si el RSS creó otra versión
    -- mientras el lote estaba siendo procesado por el modelo.
    IF EXISTS (
        SELECT 1
        FROM jsonb_to_recordset(p_items) AS x(
            article_id uuid,
            article_version_id uuid
        )
        LEFT JOIN public.article_versions av
          ON av.id = x.article_version_id
         AND av.article_id = x.article_id
        WHERE av.id IS NULL
           OR EXISTS (
               SELECT 1
               FROM public.article_versions newer
               WHERE newer.article_id = x.article_id
                 AND (newer.version_no, newer.created_at) > (av.version_no, av.created_at)
           )
    ) THEN
        RAISE EXCEPTION 'Hay una versión inexistente, ajena o desactualizada';
    END IF;

    UPDATE public.article_classifications ac
       SET is_current = false
      FROM jsonb_to_recordset(p_items) AS x(article_id uuid)
     WHERE ac.article_id = x.article_id
       AND ac.is_current = true;

    INSERT INTO public.article_classifications (
        article_id,
        article_version_id,
        relevance_status,
        content_type,
        category_id,
        rationale,
        confidence,
        review_note,
        classifier_provider,
        classifier_model,
        prompt_version,
        is_current
    )
    SELECT
        x.article_id,
        x.article_version_id,
        x.relevance_status,
        x.content_type,
        x.category_id,
        x.rationale,
        x.confidence,
        x.review_note,
        COALESCE(x.classifier_provider, 'gemini'),
        x.classifier_model,
        COALESCE(x.prompt_version, 'editorial-v1'),
        true
    FROM jsonb_to_recordset(p_items) AS x(
        article_id uuid,
        article_version_id uuid,
        relevance_status text,
        content_type text,
        category_id smallint,
        rationale text,
        confidence numeric,
        review_note text,
        classifier_provider text,
        classifier_model text,
        prompt_version text
    );

    GET DIAGNOSTICS inserted_count = ROW_COUNT;
    RETURN inserted_count;
END;
$$;

REVOKE ALL ON FUNCTION public.prisma_get_classification_backlog(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.prisma_save_article_classifications(jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.prisma_get_classification_backlog(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.prisma_save_article_classifications(jsonb) TO service_role;

-- Verificación:
-- SELECT * FROM public.prisma_get_classification_backlog(5);
-- Debe devolver artículos pendientes sin modificar ninguna tabla.


-- Registro persistente de llamadas reservadas por día UTC.
-- Se reserva el total de llamadas de una ejecución antes de invocar al proveedor.
CREATE TABLE IF NOT EXISTS public.classifier_daily_usage (
    usage_date date PRIMARY KEY,
    calls_reserved integer NOT NULL DEFAULT 0 CHECK (calls_reserved >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.classifier_daily_usage ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.classifier_daily_usage FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON TABLE public.classifier_daily_usage TO service_role;

CREATE OR REPLACE FUNCTION public.prisma_reserve_classification_calls(
    p_requested integer,
    p_daily_limit integer DEFAULT 2
)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public
AS $$
DECLARE
    reserved_total integer;
    utc_day date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
    IF p_requested IS NULL OR p_requested < 1 THEN
        RAISE EXCEPTION 'La reserva debe ser de al menos una llamada';
    END IF;
    IF p_daily_limit IS NULL OR p_daily_limit < 1 OR p_daily_limit > 100 THEN
        RAISE EXCEPTION 'El límite diario debe estar entre 1 y 100';
    END IF;
    IF p_requested > p_daily_limit THEN
        RAISE EXCEPTION 'La reserva solicitada supera el límite diario configurado';
    END IF;

    INSERT INTO public.classifier_daily_usage (usage_date, calls_reserved)
    VALUES (utc_day, p_requested)
    ON CONFLICT (usage_date) DO UPDATE
       SET calls_reserved = public.classifier_daily_usage.calls_reserved + EXCLUDED.calls_reserved,
           updated_at = now()
     WHERE public.classifier_daily_usage.calls_reserved + EXCLUDED.calls_reserved <= p_daily_limit
    RETURNING calls_reserved INTO reserved_total;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Se alcanzó el límite diario de % llamadas. No se invocó al modelo.', p_daily_limit;
    END IF;

    RETURN reserved_total;
END;
$$;

REVOKE ALL ON FUNCTION public.prisma_reserve_classification_calls(integer, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.prisma_reserve_classification_calls(integer, integer) TO service_role;

-- Verificación de cuota:
-- SELECT * FROM public.classifier_daily_usage ORDER BY usage_date DESC LIMIT 7;
