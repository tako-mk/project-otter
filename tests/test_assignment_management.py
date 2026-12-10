import unittest

from sqlalchemy import select
from sqlalchemy.orm import Session

import test_groups
from app.models import Assignment, File, GroupMember, Submission, SubjectMember


class AssignmentManagementTests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def status(self, assignment_id=1):
        response = self.client.get(f"/assignments/{assignment_id}/submission-status", headers=self.teacher)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def insert_submission(self, student_id=2, content="Report", timestamp="2026-12-02T03:00:00+00:00"):
        with self.engine.begin() as connection:
            result = connection.exec_driver_sql(
                "INSERT INTO public.submissions (assignment_id, student_id, content, created_at) VALUES (1, ?, ?, ?) RETURNING id",
                (student_id, content, timestamp),
            )
            return result.scalar_one()

    def test_partial_update_preserves_identity_deadline_and_submissions(self):
        submission_id = self.insert_submission()
        before = self.client.get("/assignments/1", headers=self.teacher).json()
        response = self.client.patch("/assignments/1", headers=self.teacher, json={"title": "  変更後  "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["title"], "変更後")
        for key in ("id", "channel_id", "created_at", "deadline", "description"):
            self.assertEqual(response.json()[key], before[key])
        response = self.client.patch("/assignments/1", headers=self.teacher, json={"description": " New instructions "})
        self.assertEqual(response.json()["description"], "New instructions")
        response = self.client.patch("/assignments/1", headers=self.teacher, json={"description": None})
        self.assertIsNone(response.json()["description"])
        with Session(self.engine) as session:
            self.assertEqual(session.get(Submission, submission_id).content, "Report")

    def test_invalid_update_fields_titles_and_timezone_are_rejected(self):
        for body in ({}, {"title": " "}, {"title": None}, {"title": "x" * 201}, {"channel_id": 2}, {"deleted_at": None}, {"deadline": "2026-12-02T12:00:00+09:00"}):
            self.assertEqual(self.client.patch("/assignments/1", headers=self.teacher, json=body).status_code, 422, body)
        self.assertEqual(self.client.get("/assignments/1", headers=self.teacher).json()["title"], "Past deadline")

    def test_deadline_edits_recalculate_lateness_in_japan_time(self):
        submission_id = self.insert_submission(timestamp="2026-12-02T03:00:00+00:00")
        response = self.client.patch("/assignments/1", headers=self.teacher, json={"deadline": "2026-12-02T12:00:00"})
        self.assertEqual(response.status_code, 200)
        row = self.status()["students"][0]
        self.assertEqual(row["status"], "submitted")
        self.assertFalse(row["latest_submission"]["is_late"])
        self.client.patch("/assignments/1", headers=self.teacher, json={"deadline": "2026-12-02T11:59:59"})
        row = self.status()["students"][0]
        self.assertEqual(row["status"], "late")
        self.client.patch("/assignments/1", headers=self.teacher, json={"deadline": None})
        row = self.status()["students"][0]
        self.assertEqual(row["status"], "submitted")
        self.assertIsNone(row["latest_submission"]["is_late"])
        self.assertEqual(row["latest_submission"]["id"], submission_id)

    def test_status_contains_unsubmitted_current_students_only(self):
        data = self.status()
        self.assertEqual(data["total_students"], 2)
        self.assertEqual(data["unsubmitted_count"], 2)
        self.assertEqual(data["submitted_count"], 0)
        self.assertEqual([student["student_id"] for student in data["students"]], [2, 3])
        self.assertTrue(all(student["status"] == "not_submitted" and student["latest_submission"] is None and student["submission_count"] == 0 for student in data["students"]))
        self.assertNotIn("email", data["students"][0])

    def test_latest_submission_uses_timestamp_then_id_and_counts_resubmissions(self):
        first = self.insert_submission(timestamp="2026-12-02T03:00:00+00:00")
        self.insert_submission(content="Second", timestamp="2026-12-02T04:00:00+00:00")
        latest = self.insert_submission(content="Latest", timestamp="2026-12-02T04:00:00+00:00")
        self.insert_submission(student_id=5, content="Former student")
        data = self.status()
        self.assertEqual((data["submitted_count"], data["late_count"], data["unsubmitted_count"]), (1, 1, 1))
        row = data["students"][0]
        self.assertEqual(row["submission_count"], 3)
        self.assertEqual(row["latest_submission"]["id"], latest)
        self.assertNotEqual(row["latest_submission"]["id"], first)
        self.assertEqual(row["status"], "late")
        history = self.client.get("/assignments/1/submissions", headers=self.teacher).json()
        self.assertEqual(len(history), 4)
        self.assertIn(5, [submission["student_id"] for submission in history])

    def test_management_and_status_require_member_teacher(self):
        for method, path, body in (
            ("PATCH", "/assignments/1", {"title": "x"}),
            ("DELETE", "/assignments/1", {"confirm_title": "Past deadline"}),
            ("GET", "/assignments/1/submission-status", None),
        ):
            self.assertEqual(self.client.request(method, path, json=body).status_code, 401)
            for headers in (self.student, self.outsider):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403)

    def test_delete_requires_latest_title(self):
        self.assertEqual(self.client.request("DELETE", "/assignments/1", headers=self.teacher, json={"confirm_title": "wrong"}).status_code, 422)
        self.client.patch("/assignments/1", headers=self.teacher, json={"title": "Renamed"})
        self.assertEqual(self.client.request("DELETE", "/assignments/1", headers=self.teacher, json={"confirm_title": "Past deadline"}).status_code, 422)
        self.assertEqual(self.client.request("DELETE", "/assignments/1", headers=self.teacher, json={"confirm_title": "Renamed"}).status_code, 204)
        self.assertEqual(self.client.request("DELETE", "/assignments/1", headers=self.teacher, json={"confirm_title": "Renamed"}).status_code, 404)

    def test_deletion_preserves_history_but_blocks_task_submissions_and_downloads(self):
        submission_id = self.insert_submission()
        with Session(self.engine) as session:
            file = File(filename="report.txt", path="attachments/2/report", uploaded_by=2, submission_id=submission_id, is_public=False)
            session.add(file); session.flush(); file_id = file.id; session.commit()
        response = self.client.request("DELETE", "/assignments/1", headers=self.teacher, json={"confirm_title": "Past deadline"})
        self.assertEqual(response.status_code, 204, response.text)
        for headers in (self.teacher, self.student):
            for path in ("/assignments/1", "/assignments/1/submissions", "/assignments/1/submissions/me", "/assignments/1/submission-status", f"/submissions/{submission_id}/files", f"/files/{file_id}/download"):
                self.assertEqual(self.client.get(path, headers=headers).status_code, 404, path)
        self.assertEqual(self.client.post("/assignments/1/submissions", headers=self.student, json={"content": "x"}).status_code, 404)
        self.assertEqual(self.client.patch("/assignments/1", headers=self.teacher, json={"title": "Restore"}).status_code, 404)
        self.assertNotIn(1, [assignment["id"] for assignment in self.client.get("/channels/1/assignments", headers=self.student).json()])
        self.storage.signed_download_url.assert_not_called()
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Assignment, 1).deleted_at)
            self.assertIsNotNone(session.get(Submission, submission_id))
            self.assertEqual(session.get(File, file_id).submission_id, submission_id)

    def test_withdrawn_students_leave_status_but_remain_in_history(self):
        self.insert_submission()
        self.assertEqual(self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": [1, 3]}).status_code, 200)
        self.assertEqual([student["student_id"] for student in self.status()["students"]], [3])
        self.assertEqual(len(self.client.get("/assignments/1/submissions", headers=self.teacher).json()), 1)
        self.assertEqual(self.client.get("/assignments/1/submissions/me", headers=self.student).status_code, 403)

    def test_empty_roster_and_duplicate_memberships_are_handled(self):
        with Session(self.engine) as session:
            session.add_all([GroupMember(group_id=1, user_id=2), SubjectMember(subject_id=1, user_id=2)])
            session.commit()
        self.assertEqual(self.status()["total_students"], 2)
        self.assertEqual(self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": [1]}).status_code, 200)
        data = self.status()
        self.assertEqual(data["students"], [])
        self.assertEqual(data["total_students"], 0)

    def test_deleted_channel_blocks_management_and_status(self):
        self.assertEqual(self.client.patch("/channels/1", headers=self.teacher, json={"name": "課題"}).status_code, 200)
        self.assertEqual(self.client.request("DELETE", "/channels/1", headers=self.teacher, json={"confirm_name": "課題"}).status_code, 204)
        self.assertEqual(self.client.get("/assignments/1/submission-status", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.patch("/assignments/1", headers=self.teacher, json={"title": "x"}).status_code, 404)

    def test_missing_and_legacy_title_can_be_handled(self):
        self.assertEqual(self.client.get("/assignments/999/submission-status", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.patch("/assignments/999", headers=self.teacher, json={"title": "x"}).status_code, 404)
        self.assertEqual(self.client.patch("/assignments/3", headers=self.teacher, json={"title": "Legacy fixed"}).status_code, 200)
        self.assertEqual(self.client.request("DELETE", "/assignments/3", headers=self.teacher, json={"confirm_title": "Legacy fixed"}).status_code, 204)


if __name__ == "__main__":
    unittest.main()
