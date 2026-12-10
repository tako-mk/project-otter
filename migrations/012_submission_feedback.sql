BEGIN;
CREATE TABLE IF NOT EXISTS public.submission_feedback (
    submission_id bigint PRIMARY KEY REFERENCES public.submissions(id) ON DELETE CASCADE,
    draft_comment text,
    published_comment text,
    returned_by integer REFERENCES public.users(id) ON DELETE SET NULL,
    returned_at timestamptz,
    updated_by integer REFERENCES public.users(id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    version integer NOT NULL DEFAULT 0 CHECK (version >= 0)
);
ALTER TABLE public.submission_feedback ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.submission_feedback FROM anon, authenticated;
ALTER TABLE public.notifications ADD COLUMN IF NOT EXISTS submission_id bigint REFERENCES public.submissions(id) ON DELETE CASCADE;
ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_target_check;
ALTER TABLE public.notifications ADD CONSTRAINT notifications_target_check CHECK (
    (kind = 'post_created' AND post_id IS NOT NULL AND assignment_id IS NULL AND submission_id IS NULL)
    OR (kind IN ('assignment_created', 'deadline_changed') AND assignment_id IS NOT NULL AND post_id IS NULL AND submission_id IS NULL)
    OR (kind = 'feedback_returned' AND assignment_id IS NOT NULL AND submission_id IS NOT NULL AND post_id IS NULL)
);
COMMIT;
