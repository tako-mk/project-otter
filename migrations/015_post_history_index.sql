BEGIN;
CREATE INDEX IF NOT EXISTS posts_channel_active_id_idx ON public.posts (channel_id, id) WHERE deleted_at IS NULL;
COMMIT;
