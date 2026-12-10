BEGIN;

ALTER TABLE public.posts ADD COLUMN IF NOT EXISTS deleted_at timestamptz;

COMMIT;
