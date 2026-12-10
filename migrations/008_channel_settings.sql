BEGIN;

ALTER TABLE public.channels ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

COMMIT;
