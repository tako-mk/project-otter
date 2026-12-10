import unittest
from sqlalchemy import text
import test_groups


class FeedbackAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def get(self, headers=None, draft=False, submission_id=1):
        return self.client.get(f"/submissions/{submission_id}/feedback" + ("/draft" if draft else ""), headers=headers or self.teacher)

    def save(self, comment="よくできています", version=0, headers=None, submission_id=1):
        return self.client.put(f"/submissions/{submission_id}/feedback/draft", headers=headers or self.teacher, json={"comment": comment, "version": version})

    def publish(self, version=1, headers=None, submission_id=1):
        return self.client.post(f"/submissions/{submission_id}/feedback/return", headers=headers or self.teacher, json={"version": version})

    def sql(self, sql):
        with self.engine.begin() as db:
            db.execute(text(sql))

    def test_draft_private_until_return_and_only_student_notified(self):
        self.assertIsNone(self.get(self.student).json()["comment"])
        response = self.save()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["version"], 1)
        student = self.get(self.student).json()
        self.assertIsNone(student["comment"])
        self.assertNotIn("draft_comment", student)
        self.assertNotIn("version", student)
        self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 0)
        response = self.publish()
        self.assertEqual(response.status_code, 200, response.text)
        student = self.get(self.student).json()
        self.assertEqual(student["comment"], "よくできています")
        self.assertEqual(student["reviewer_username"], "user1")
        self.assertIsNotNone(student["returned_at"])
        inbox = self.client.get("/notifications", headers=self.student).json()["items"]
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["kind"], "feedback_returned")
        self.assertEqual(inbox[0]["submission_id"], 1)
        for headers in (self.teacher, self.other_student):
            self.assertEqual(self.client.get("/notifications/summary", headers=headers).json()["unread_count"], 0)

    def test_edit_after_return_keeps_published_snapshot(self):
        self.save(); self.publish()
        response = self.save("書き直した下書き", version=2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.get(self.student).json()["comment"], "よくできています")
        self.assertEqual(self.get(draft=True).json()["draft_comment"], "書き直した下書き")
        self.assertEqual(self.publish(version=3).status_code, 200)
        self.assertEqual(self.get(self.student).json()["comment"], "書き直した下書き")
        self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 2)

    def test_version_conflicts_and_duplicate_return_do_not_overwrite_or_notify(self):
        self.save()
        self.assertEqual(self.save("他の画面", version=0).status_code, 409)
        self.assertEqual(self.publish(version=0).status_code, 409)
        self.assertEqual(self.publish().status_code, 200)
        self.assertEqual(self.publish().status_code, 409)
        self.assertEqual(self.publish(version=2).status_code, 409)
        self.assertEqual(self.get(draft=True).json()["draft_comment"], "よくできています")
        self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 1)

    def test_empty_comments_cannot_be_returned_and_clearing_draft_preserves_publication(self):
        self.assertEqual(self.publish(version=0).status_code, 422)
        self.assertEqual(self.save("   ").status_code, 200)
        self.assertEqual(self.publish().status_code, 422)
        self.save("公開コメント", version=1); self.publish(version=2)
        self.save(None, version=3)
        self.assertEqual(self.publish(version=4).status_code, 422)
        self.assertEqual(self.get(self.student).json()["comment"], "公開コメント")

    def test_access_and_extra_fields(self):
        for headers in (self.student, self.other_student):
            self.assertEqual(self.get(headers, draft=True).status_code, 403)
            self.assertEqual(self.save(headers=headers).status_code, 403)
            self.assertEqual(self.publish(headers=headers).status_code, 403)
        self.assertEqual(self.get(self.other_student).status_code, 403)
        self.assertEqual(self.get(self.outsider).status_code, 403)
        self.assertEqual(self.save(headers=self.outsider).status_code, 403)
        self.assertEqual(self.client.get("/submissions/1/feedback").status_code, 401)
        self.assertEqual(self.get(submission_id=999).status_code, 404)
        for body in ({"comment": "x", "version": -1}, {"comment": "x", "version": 0, "returned_by": 2}, {"comment": "x"}, {"comment": "x" * 10001, "version": 0}):
            response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json=body)
            self.assertEqual(response.status_code, 422, response.text)

    def test_each_resubmission_keeps_separate_feedback(self):
        self.save(); self.publish()
        response = self.client.post("/assignments/3/submissions", headers=self.student, json={"content": "再提出"})
        self.assertEqual(response.status_code, 201, response.text)
        submission_id = response.json()["id"]
        self.assertIsNone(self.get(self.student, submission_id=submission_id).json()["comment"])
        self.save("再提出へのコメント", submission_id=submission_id)
        self.publish(submission_id=submission_id)
        self.assertEqual(self.get(self.student, submission_id=submission_id).json()["comment"], "再提出へのコメント")
        self.assertEqual(self.get(self.student).json()["comment"], "よくできています")

    def test_removed_student_cannot_receive_return_or_read_feedback(self):
        self.save()
        self.sql("DELETE FROM public.subject_members WHERE user_id = 2")
        self.assertEqual(self.publish().status_code, 409)
        self.assertEqual(self.get(self.student).status_code, 403)
        self.assertEqual(self.get(draft=True).status_code, 200)
        self.assertEqual(self.save("教員用メモ", version=1).status_code, 200)

    def test_feedback_is_read_only_after_viewing_it_and_keeps_new_returns(self):
        self.save(); self.publish()
        channel_cursor = self.client.get("/channels/1/read-state", headers=self.student).json()["latest_id"]
        self.client.post("/channels/1/read", headers=self.student, json={"through_id": channel_cursor})
        self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 1)
        cursor = self.get(self.student).json()["notification_through_id"]
        self.save("新しい返却", version=2); self.publish(version=3)
        response = self.client.post("/submissions/1/feedback/read", headers=self.student, json={"through_id": cursor})
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 1)
        self.assertEqual(self.client.post("/submissions/1/feedback/read", headers=self.other_student, json={"through_id": cursor}).status_code, 403)
        self.assertEqual(self.client.post("/submissions/1/feedback/read", headers=self.teacher, json={"through_id": cursor}).status_code, 403)

    def test_soft_deleted_targets_hide_feedback_and_notifications(self):
        self.save(); self.publish()
        for table, record_id in (("assignments", 3), ("channels", 1), ("subjects", 1), ("groups", 1)):
            self.sql(f"UPDATE public.{table} SET deleted_at = CURRENT_TIMESTAMP WHERE id = {record_id}")
            self.assertIn(self.get(self.student).status_code, (403, 404))
            self.assertIn(self.get(draft=True).status_code, (403, 404))
            self.assertIn(self.save(version=2).status_code, (403, 404))
            self.assertIn(self.publish(version=2).status_code, (403, 404))
            self.assertEqual(self.client.get("/notifications/summary", headers=self.student).json()["unread_count"], 0)
            self.sql(f"UPDATE public.{table} SET deleted_at = NULL WHERE id = {record_id}")


if __name__ == "__main__":
    unittest.main()
