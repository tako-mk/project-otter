BEGIN;

-- Preserve existing memberships and only add missing active ancestors.
LOCK TABLE public.group_members IN SHARE ROW EXCLUSIVE MODE;

WITH RECURSIVE ancestry AS (
    SELECT id AS descendant_id, id AS ancestor_id, parent_id, ARRAY[id] AS visited
    FROM public.groups
    WHERE deleted_at IS NULL
    UNION ALL
    SELECT a.descendant_id, p.id, p.parent_id, a.visited || p.id
    FROM ancestry a
    JOIN public.groups p ON p.id = a.parent_id
    WHERE p.deleted_at IS NULL AND NOT (p.id = ANY(a.visited))
), valid_lineages AS (
    SELECT DISTINCT descendant_id FROM ancestry WHERE parent_id IS NULL
), missing_memberships AS (
    SELECT DISTINCT a.ancestor_id AS group_id, m.user_id
    FROM ancestry a
    JOIN valid_lineages v ON v.descendant_id = a.descendant_id
    JOIN public.group_members m ON m.group_id = a.descendant_id
    WHERE m.user_id IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM public.group_members existing
          WHERE existing.group_id = a.ancestor_id AND existing.user_id = m.user_id
      )
)
INSERT INTO public.group_members (group_id, user_id)
SELECT group_id, user_id FROM missing_memberships;

COMMIT;
