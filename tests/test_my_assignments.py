import unittest
from sqlalchemy import text
import test_groups


class MyAssignmentsAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def page(self, query="", headers=None):
        response = self.client.get("/me/assignments" + query, headers=headers or self.student)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def sql(self, sql):
        with self.engine.begin() as db:
            db.execute(text(sql))

    def test_current_student_assignments_include_unsubmitted_and_own_latest_only(self):
        page = self.page()
        self.assertEqual(page["total"], 3)
        self.assertEqual([item["id"] for item in page["items"]], [1, 3, 2])
        self.assertEqual(page["summary"], {"total": 3, "not_submitted": 2, "submitted": 1, "returned": 0})
        submitted = next(item for item in page["items"] if item["id"] == 3)
        self.assertEqual(submitted["latest_submission_id"], 1)
        self.assertEqual(submitted["group_name"], "Group")
        self.assertEqual(submitted["subject_name"], "Subject")
        self.assertNotIn("draft_comment", submitted)
        self.assertNotIn("draft_score", submitted)
        self.assertEqual(self.page(headers=self.other_student)["summary"]["not_submitted"], 3)

    def test_status_search_and_pagination_keep_summary_for_all(self):
        first = self.page("?limit=1")
        second = self.page("?limit=1&offset=1")
        self.assertEqual((first["items"][0]["id"], second["items"][0]["id"]), (1, 3))
        self.assertEqual(self.page("?offset=100")["items"], [])
        unsubmitted = self.page("?status=not_submitted")
        self.assertEqual(unsubmitted["total"], 2)
        self.assertEqual(unsubmitted["summary"]["total"], 3)
        self.assertEqual(self.page("?status=submitted")["items"][0]["id"], 3)
        self.assertEqual(self.page("?status=returned")["total"], 0)
        self.assertEqual(self.page("?q=Past")["total"], 1)
        self.assertEqual(self.page("?q=Subject")["total"], 3)
        self.assertEqual(self.page("?q=missing")["total"], 0)
        self.sql("UPDATE public.assignments SET title = '100%_report' WHERE id = 2")
        self.assertEqual(self.page("?q=%25_")["total"], 1)

    def test_all_member_subjects_and_groups_are_included(self):
        self.sql("INSERT INTO public.groups (id, name) VALUES (2, 'Another group')")
        self.sql("INSERT INTO public.subjects (id, group_id, name) VALUES (3, 2, 'Another subject')")
        self.sql("INSERT INTO public.channels (id, subject_id, name, channel_type) VALUES (5, 3, 'Reports', 'assignment')")
        self.sql("INSERT INTO public.assignments (id, channel_id, title) VALUES (7, 5, 'Another assignment')")
        self.sql("INSERT INTO public.subject_members (subject_id, user_id) VALUES (3, 2)")
        self.assertEqual(self.page()["total"], 3)
        self.sql("INSERT INTO public.group_members (group_id, user_id) VALUES (2, 2)")
        item = self.page("?q=Another group")["items"][0]
        self.assertEqual((item["id"], item["subject_id"], item["channel_id"]), (7, 3, 5))
        self.assertEqual(self.page()["total"], 4)

    def test_drafts_hidden_and_returned_zero_score_exposes_only_published_snapshot(self):
        self.client.patch("/assignments/3", headers=self.teacher, json={"max_points": 100})
        response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": 0, "score": 0, "max_points": 100, "comment": "Private"})
        self.assertEqual(response.status_code, 200)
        item = self.page("?status=submitted")["items"][0]
        self.assertIsNone(item["score"])
        self.assertNotIn("comment", item)
        self.client.post("/submissions/1/feedback/return", headers=self.teacher, json={"version": 1})
        item = self.page("?status=returned")["items"][0]
        self.assertEqual((item["score"], item["score_max_points"]), (0, 100))
        self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": 2, "score": 90, "max_points": 100, "comment": "Secret new draft"})
        item = self.page("?status=returned")["items"][0]
        self.assertEqual(item["score"], 0)
        self.assertEqual(self.page()["summary"]["returned"], 1)

    def test_resubmission_uses_latest_timestamp_then_id_and_other_students_do_not_affect_it(self):
        self.sql("UPDATE public.submissions SET created_at = '2026-12-01T00:00:00+00:00' WHERE id = 1")
        self.sql("INSERT INTO public.submission_feedback (submission_id, published_comment, returned_at) VALUES (1, 'Returned', CURRENT_TIMESTAMP)")
        self.sql("INSERT INTO public.submissions (id, assignment_id, student_id, content, created_at) VALUES (2, 3, 2, 'Second', '2026-12-03T01:00:00+00:00'), (3, 3, 2, 'Third', '2026-12-03T01:00:00+00:00'), (4, 3, 3, 'Other student', '2026-12-04T01:00:00+00:00')")
        item = self.page("?status=submitted")["items"][0]
        self.assertEqual(item["latest_submission_id"], 3)
        self.assertIsNone(item["returned_at"])
        self.assertEqual(self.page()["summary"]["returned"], 0)

    def test_deadline_sort_nulls_last_newest_sort_and_late_flag(self):
        self.sql("UPDATE public.assignments SET deadline = '2026-12-03 12:00:00' WHERE id = 3")
        self.sql("UPDATE public.submissions SET created_at = '2026-12-03T03:00:00+00:00' WHERE id = 1")
        self.assertEqual([item["id"] for item in self.page()["items"]], [1, 3, 2])
        item = self.page("?status=submitted")["items"][0]
        self.assertFalse(item["is_late"])
        self.sql("UPDATE public.submissions SET created_at = '2026-12-03T03:00:01+00:00' WHERE id = 1")
        self.assertTrue(self.page("?status=submitted")["items"][0]["is_late"])
        self.sql("UPDATE public.assignments SET created_at = '2026-12-01T00:00:00+00:00'")
        self.sql("UPDATE public.assignments SET created_at = '2026-12-05T00:00:00+00:00' WHERE id = 2")
        self.assertEqual(self.page("?sort=newest")["items"][0]["id"], 2)

    def test_deleted_targets_and_revoked_memberships_disappear(self):
        for mutation, restore in (
            ("UPDATE public.assignments SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.assignments SET deleted_at = NULL WHERE id = 1"),
            ("UPDATE public.channels SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.channels SET deleted_at = NULL WHERE id = 1"),
            ("UPDATE public.subjects SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.subjects SET deleted_at = NULL WHERE id = 1"),
            ("UPDATE public.groups SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.groups SET deleted_at = NULL WHERE id = 1"),
            ("DELETE FROM public.group_members WHERE user_id = 2", "INSERT INTO public.group_members (user_id, group_id) VALUES (2, 1)"),
            ("DELETE FROM public.subject_members WHERE user_id = 2", "INSERT INTO public.subject_members (user_id, subject_id) VALUES (2, 1)"),
        ):
            self.sql(mutation)
            page = self.page()
            expected = 2 if "assignments" in mutation else 0
            self.assertEqual(page["total"], expected)
            self.assertEqual(page["summary"]["total"], expected)
            self.sql(restore)

    def test_auth_role_validation_and_missing_memberships(self):
        self.assertEqual(self.client.get("/me/assignments").status_code, 401)
        self.assertEqual(self.client.get("/me/assignments", headers=self.teacher).status_code, 403)
        self.assertEqual(self.client.get("/me/assignments", headers=self.outsider).status_code, 403)
        self.assertEqual(self.page(headers=self.new_student)["total"], 0)
        for query in ("?status=graded", "?sort=invalid", "?limit=101", "?limit=0", "?offset=-1", "?q=" + "x" * 201):
            self.assertEqual(self.client.get("/me/assignments" + query, headers=self.student).status_code, 422)
        self.assertEqual(self.page("?user_id=3")["summary"]["submitted"], 1)


if __name__ == "__main__":
    unittest.main()
