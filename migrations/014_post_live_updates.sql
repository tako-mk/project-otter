BEGIN;
ALTER TABLE public.channels ADD COLUMN IF NOT EXISTS posts_version bigint NOT NULL DEFAULT 0;
ALTER TABLE public.posts ADD COLUMN IF NOT EXISTS change_version bigint NOT NULL DEFAULT 0;
ALTER TABLE public.channels ADD CONSTRAINT channels_posts_version_check CHECK (posts_version >= 0);
ALTER TABLE public.posts ADD CONSTRAINT posts_change_version_check CHECK (change_version >= 0);
CREATE INDEX IF NOT EXISTS posts_channel_change_version_idx ON public.posts (channel_id, change_version);
COMMIT;
