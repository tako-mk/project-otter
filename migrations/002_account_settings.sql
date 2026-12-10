BEGIN;

ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS auth_version integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS pending_email character varying,
    ADD COLUMN IF NOT EXISTS email_change_token_hash character varying(64),
    ADD COLUMN IF NOT EXISTS email_change_expires_at timestamp with time zone;

CREATE UNIQUE INDEX IF NOT EXISTS users_email_change_token_hash_idx
    ON public.users (email_change_token_hash);

COMMIT;
