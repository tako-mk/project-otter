-- Stop the API before running this migration in the Supabase SQL Editor.
-- All schema and data changes commit together.
BEGIN;

LOCK TABLE public.files, public.submissions IN ACCESS EXCLUSIVE MODE;

ALTER TABLE public.files
    ADD COLUMN submission_id bigint
    REFERENCES public.submissions(id);

-- Shared legacy attachments require a separate metadata row for each target.
-- Abort instead of silently dropping any existing association.
DO $$
BEGIN
    IF EXISTS (
        SELECT file_id
        FROM public.submissions
        WHERE file_id IS NOT NULL
        GROUP BY file_id
        HAVING count(*) > 1
    ) OR EXISTS (
        SELECT 1
        FROM public.files AS f
        JOIN public.submissions AS s ON s.file_id = f.id
        WHERE f.post_id IS NOT NULL
    ) THEN
        RAISE EXCEPTION
            'Shared legacy attachment found. Split its files metadata per attachment target before running this migration.';
    END IF;
END;
$$;

UPDATE public.files AS f
SET submission_id = s.id
FROM public.submissions AS s
WHERE s.file_id = f.id;

ALTER TABLE public.files
    ADD CONSTRAINT files_attachment_target_check
    CHECK (post_id IS NULL OR submission_id IS NULL);

CREATE INDEX files_submission_id_idx ON public.files (submission_id);

ALTER TABLE public.submissions DROP COLUMN file_id;

COMMIT;
