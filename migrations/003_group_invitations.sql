BEGIN;

CREATE TABLE IF NOT EXISTS public.group_invitations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_id bigint NOT NULL REFERENCES public.groups(id) ON DELETE CASCADE,
    created_by integer NOT NULL REFERENCES public.users(id),
    code_hash varchar(64) NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_public_group_invitations_group_id
    ON public.group_invitations (group_id);

CREATE TABLE IF NOT EXISTS public.group_invitation_subjects (
    invitation_id bigint NOT NULL REFERENCES public.group_invitations(id) ON DELETE CASCADE,
    subject_id bigint NOT NULL REFERENCES public.subjects(id) ON DELETE CASCADE,
    PRIMARY KEY (invitation_id, subject_id)
);

-- Invitations are handled only by the authenticated Python API.
ALTER TABLE public.group_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.group_invitation_subjects ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.group_invitations, public.group_invitation_subjects FROM anon, authenticated;

COMMIT;
