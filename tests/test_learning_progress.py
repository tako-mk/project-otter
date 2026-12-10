import unittest
from sqlalchemy import text
import test_groups


class LearningProgressTests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def sql(self, statement):
        with self.engine.begin() as connection:
            connection.execute(text(statement))

    def page(self, query="", headers=None):
        response = self.client.get("/me/learning-progress" + query, headers=headers or self.student)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_counts_include_missing_and_not_other_students(self):
        data = self.page()
        summary = data["summary"]
        self.assertEqual((summary["assignments"], summary["submitted"], summary["unsubmitted"], summary["overdue"]), (3, 1, 2, 1))
        self.assertEqual(summary["submission_rate"], 33.3)
        self.assertIsNone(summary["average_score_rate"])
        self.assertEqual(data["scores"], [])
        self.assertEqual([item["id"] for item in data["unsubmitted"]], [1, 2])
        self.assertEqual(self.page(headers=self.other_student)["summary"]["submitted"], 0)
        self.assertNotIn("content", str(data))

    def test_empty_and_permissions(self):
        for headers in (self.new_student,):
            data = self.page(headers=headers)
            self.assertEqual(data["summary"]["assignments"], 0)
            self.assertIsNone(data["summary"]["submission_rate"])
            self.assertEqual(data["subjects"], [])
        self.assertEqual(self.client.get("/me/learning-progress").status_code, 401)
        self.assertEqual(self.client.get("/me/learning-progress", headers=self.teacher).status_code, 403)
        for query in ("?subject_id=0", "?subject_id=-1", "?subject_id=x"):
            self.assertEqual(self.client.get("/me/learning-progress" + query, headers=self.student).status_code, 422)
        self.assertEqual(self.client.get("/me/learning-progress?subject_id=2", headers=self.student).status_code, 404)
        self.assertEqual(self.page("?user_id=3")["summary"]["submitted"], 1)

    def test_draft_hidden_zero_retained_and_published_snapshot_used(self):
        self.sql("INSERT INTO public.submission_feedback (submission_id, draft_score, draft_max_points, draft_comment) VALUES (1, 99, 100, 'secret draft')")
        self.assertIsNone(self.page()["summary"]["average_score_rate"])
        self.sql("UPDATE public.submission_feedback SET published_score=0, published_max_points=20, returned_at='2026-12-01T00:00:00+00:00' WHERE submission_id=1")
        data = self.page()
        self.assertEqual(data["summary"]["average_score_rate"], 0)
        self.assertEqual(data["summary"]["graded"], 1)
        self.assertEqual((data["scores"][0]["score"], data["scores"][0]["max_points"]), (0, 20))
        self.assertNotIn("secret draft", str(data))
        self.assertNotIn("draft_score", str(data))

    def test_comment_only_return_not_treated_as_zero(self):
        self.sql("INSERT INTO public.submission_feedback (submission_id, published_comment, returned_at) VALUES (1, 'Good', CURRENT_TIMESTAMP)")
        summary = self.page()["summary"]
        self.assertEqual(summary["returned"], 1)
        self.assertEqual(summary["graded"], 0)
        self.assertIsNone(summary["average_score_rate"])

    def test_latest_resubmission_replaces_previous_score_and_tie_uses_id(self):
        self.sql("UPDATE public.submissions SET created_at='2026-11-01T00:00:00+00:00' WHERE id=1")
        self.sql("INSERT INTO public.submission_feedback (submission_id, published_score, published_max_points, returned_at) VALUES (1, 80, 100, '2026-11-02T00:00:00+00:00')")
        self.assertEqual(self.page()["summary"]["average_score_rate"], 80)
        self.sql("INSERT INTO public.submissions (id, assignment_id, student_id, created_at) VALUES (2, 3, 2, '2026-12-01T00:00:00+00:00'), (3, 3, 2, '2026-12-01T00:00:00+00:00'), (4, 3, 3, '2026-12-02T00:00:00+00:00')")
        self.sql("INSERT INTO public.submission_feedback (submission_id, published_score, published_max_points, returned_at) VALUES (2, 20, 100, CURRENT_TIMESTAMP), (4, 100, 100, CURRENT_TIMESTAMP)")
        self.assertEqual(self.page()["summary"]["submitted"], 1)
        self.assertEqual(self.page()["summary"]["graded"], 0)
        self.assertEqual(self.page()["scores"], [])

    def test_japan_deadline_boundary_and_latest_late_submission(self):
        self.sql("UPDATE public.assignments SET deadline='2026-12-03 12:00:00' WHERE id=3")
        self.sql("UPDATE public.submissions SET created_at='2026-12-03T03:00:00+00:00' WHERE id=1")
        self.assertEqual(self.page()["summary"]["late_submissions"], 0)
        self.sql("UPDATE public.submissions SET created_at='2026-12-03T03:00:01+00:00' WHERE id=1")
        self.assertEqual(self.page()["summary"]["late_submissions"], 1)
        self.sql("UPDATE public.assignments SET deadline=NULL WHERE id=3")
        self.assertEqual(self.page()["summary"]["late_submissions"], 0)

    def test_percentage_average_not_raw_point_average_and_subject_filter(self):
        self.sql("INSERT INTO public.subject_members (subject_id, user_id) VALUES (2, 2)")
        self.sql("INSERT INTO public.submissions (id, assignment_id, student_id) VALUES (2, 5, 2)")
        self.sql("INSERT INTO public.submission_feedback (submission_id, published_score, published_max_points, returned_at) VALUES (1, 10, 20, '2026-11-02T00:00:00+00:00'), (2, 100, 100, '2026-11-01T00:00:00+00:00')")
        data = self.page()
        self.assertEqual(data["summary"]["average_score_rate"], 75)
        self.assertEqual([item["id"] for item in data["scores"]], [5, 3])
        filtered = self.page("?subject_id=2")
        self.assertEqual(filtered["summary"]["assignments"], 1)
        self.assertEqual(filtered["summary"]["average_score_rate"], 100)
        self.assertEqual(len(filtered["subjects"]), 2)
        self.assertEqual([item["id"] for item in filtered["scores"]], [5])

    def test_deleted_records_and_membership_revocation_are_excluded(self):
        for mutation, restore in (
            ("UPDATE public.assignments SET deleted_at=CURRENT_TIMESTAMP WHERE id=1", "UPDATE public.assignments SET deleted_at=NULL WHERE id=1"),
            ("UPDATE public.channels SET deleted_at=CURRENT_TIMESTAMP WHERE id=1", "UPDATE public.channels SET deleted_at=NULL WHERE id=1"),
            ("UPDATE public.subjects SET deleted_at=CURRENT_TIMESTAMP WHERE id=1", "UPDATE public.subjects SET deleted_at=NULL WHERE id=1"),
            ("UPDATE public.groups SET deleted_at=CURRENT_TIMESTAMP WHERE id=1", "UPDATE public.groups SET deleted_at=NULL WHERE id=1"),
            ("DELETE FROM public.group_members WHERE user_id=2", "INSERT INTO public.group_members (group_id,user_id) VALUES (1,2)"),
            ("DELETE FROM public.subject_members WHERE user_id=2", "INSERT INTO public.subject_members (subject_id,user_id) VALUES (1,2)"),
        ):
            self.sql(mutation)
            self.assertEqual(self.page()["summary"]["assignments"], 2 if "assignments" in mutation else 0)
            self.sql(restore)

    def test_bounded_detail_lists_do_not_truncate_counts(self):
        for index in range(10, 45):
            self.sql(f"INSERT INTO public.assignments (id,channel_id,title) VALUES ({index},1,'Scored {index}')")
            self.sql(f"INSERT INTO public.submissions (id,assignment_id,student_id) VALUES ({index},{index},2)")
            self.sql(f"INSERT INTO public.submission_feedback (submission_id,published_score,published_max_points,returned_at) VALUES ({index},50,100,'2026-12-01T00:00:00+00:00')")
        data = self.page()
        self.assertEqual(data["scores_total"], 35)
        self.assertEqual(len(data["scores"]), 30)
        self.assertEqual(data["summary"]["assignments"], 38)
        for index in range(50, 75):
            self.sql(f"INSERT INTO public.assignments (id,channel_id,title) VALUES ({index},1,'Missing {index}')")
        data = self.page()
        self.assertEqual(data["unsubmitted_total"], 27)
        self.assertEqual(len(data["unsubmitted"]), 20)


if __name__ == "__main__":
    unittest.main()
