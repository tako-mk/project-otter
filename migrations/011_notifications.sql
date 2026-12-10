BEGIN;

CREATE TABLE IF NOT EXISTS public.notifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id integer NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    actor_id integer REFERENCES public.users(id) ON DELETE SET NULL,
    channel_id bigint NOT NULL REFERENCES public.channels(id) ON DELETE CASCADE,
    post_id bigint REFERENCES public.posts(id) ON DELETE CASCADE,
    assignment_id bigint REFERENCES public.assignments(id) ON DELETE CASCADE,
    kind varchar(32) NOT NULL,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT notifications_target_check CHECK (
        (kind = 'post_created' AND post_id IS NOT NULL AND assignment_id IS NULL)
        OR (kind IN ('assignment_created', 'deadline_changed') AND assignment_id IS NOT NULL AND post_id IS NULL)
    )
);
CREATE INDEX IF NOT EXISTS notifications_user_read_idx ON public.notifications (user_id, read_at, id);
CREATE INDEX IF NOT EXISTS notifications_user_channel_idx ON public.notifications (user_id, channel_id, id);
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.notifications FROM anon, authenticated;

COMMIT;
