BEGIN;

ALTER TABLE public.groups ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

COMMIT;
