BEGIN;
ALTER TABLE public.assignments ADD COLUMN IF NOT EXISTS max_points integer;
ALTER TABLE public.assignments ADD CONSTRAINT assignments_max_points_check CHECK (max_points BETWEEN 1 AND 100000);
ALTER TABLE public.submission_feedback ADD COLUMN IF NOT EXISTS draft_score integer;
ALTER TABLE public.submission_feedback ADD COLUMN IF NOT EXISTS draft_max_points integer;
ALTER TABLE public.submission_feedback ADD COLUMN IF NOT EXISTS published_score integer;
ALTER TABLE public.submission_feedback ADD COLUMN IF NOT EXISTS published_max_points integer;
ALTER TABLE public.submission_feedback ADD CONSTRAINT feedback_draft_score_check CHECK (
    (draft_score IS NULL AND draft_max_points IS NULL) OR
    (draft_score IS NOT NULL AND draft_max_points IS NOT NULL AND draft_max_points BETWEEN 1 AND 100000 AND draft_score BETWEEN 0 AND draft_max_points));
ALTER TABLE public.submission_feedback ADD CONSTRAINT feedback_published_score_check CHECK (
    (published_score IS NULL AND published_max_points IS NULL) OR
    (published_score IS NOT NULL AND published_max_points IS NOT NULL AND published_max_points BETWEEN 1 AND 100000 AND published_score BETWEEN 0 AND published_max_points));
COMMIT;
