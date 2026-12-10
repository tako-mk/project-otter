BEGIN;

ALTER TABLE public.subjects ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

COMMIT;
