BEGIN;

ALTER TABLE public.assignments ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
CREATE INDEX IF NOT EXISTS submissions_assignment_student_latest_idx
    ON public.submissions (assignment_id, student_id, created_at DESC, id DESC);

COMMIT;
