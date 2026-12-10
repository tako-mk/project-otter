BEGIN;
CREATE TABLE IF NOT EXISTS public.channel_members (
    channel_id bigint NOT NULL REFERENCES public.channels(id) ON DELETE CASCADE,
    user_id integer NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (channel_id, user_id)
);
CREATE INDEX IF NOT EXISTS channel_members_user_channel_idx ON public.channel_members(user_id, channel_id);
ALTER TABLE public.channel_members ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.channel_members FROM anon, authenticated;
COMMIT;
