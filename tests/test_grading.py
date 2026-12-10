import unittest
from sqlalchemy import text
import test_groups


class GradingAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def max_points(self, points=100):
        return self.client.patch("/assignments/3", headers=self.teacher, json={"max_points": points})

    def save(self, score=80, version=0, comment=None, max_points=100):
        return self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": version, "comment": comment, "score": score, "max_points": max_points})

    def publish(self, version=1):
        return self.client.post("/submissions/1/feedback/return", headers=self.teacher, json={"version": version})

    def public(self):
        return self.client.get("/submissions/1/feedback", headers=self.student).json()

    def roster(self):
        return self.client.get("/assignments/3/submission-status", headers=self.teacher).json()["students"][0]

    def test_assignment_max_points_validation_and_permissions(self):
        response = self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "Scored", "max_points": 50})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["max_points"], 50)
        for value in (0, -1, 100001, 1.5, True, "100"):
            self.assertEqual(self.max_points(value).status_code, 422)
        self.assertEqual(self.max_points(None).status_code, 200)
        self.assertEqual(self.client.patch("/assignments/3", headers=self.student, json={"max_points": 100}).status_code, 403)

    def test_score_only_draft_private_returned_and_zero_valid(self):
        self.max_points()
        response = self.save(score=0)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["draft_score"], 0)
        self.assertIsNone(self.public()["score"])
        self.assertNotIn("draft_score", self.public())
        self.assertEqual(self.roster()["grading_status"], "graded")
        response = self.publish()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((self.public()["score"], self.public()["max_points"]), (0, 100))
        self.assertEqual(self.roster()["grading_status"], "returned")
        self.assertEqual(self.roster()["score"], 0)
        self.assertEqual(self.publish(version=2).status_code, 409)

    def test_out_of_range_scores_and_no_scoring_assignment(self):
        self.assertEqual(self.save().status_code, 409)
        self.assertEqual(self.save(max_points=None).status_code, 422)
        self.max_points()
        for value in (-1, 101, 1.5, True, "20"):
            self.assertEqual(self.save(score=value).status_code, 422)
        self.assertEqual(self.save(score=100).status_code, 200)

    def test_score_edit_does_not_leak_until_return_and_same_comment_can_re_return(self):
        self.max_points(); self.save(comment="Feedback"); self.publish()
        self.save(score=90, version=2, comment="Feedback")
        self.assertEqual(self.public()["score"], 80)
        self.assertEqual(self.roster()["grading_status"], "graded")
        self.assertEqual(self.publish(version=3).status_code, 200)
        self.assertEqual(self.public()["score"], 90)
        self.assertEqual(self.roster()["grading_status"], "returned")

    def test_max_points_changes_preserve_published_snapshot_and_require_resave(self):
        self.max_points(); self.save(); self.publish()
        self.assertEqual(self.max_points(50).status_code, 409)
        self.assertEqual(self.max_points(None).status_code, 409)
        self.assertEqual(self.max_points(120).status_code, 200)
        self.assertEqual((self.public()["score"], self.public()["max_points"]), (80, 100))
        self.assertEqual(self.publish(version=2).status_code, 409)
        self.assertEqual(self.save(version=2).status_code, 409)
        response = self.save(version=2, max_points=120)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.publish(version=3).status_code, 200)
        self.assertEqual((self.public()["score"], self.public()["max_points"]), (80, 120))

    def test_legacy_comment_save_keeps_score_and_clearing_score_preserves_published(self):
        self.max_points(); self.save(); self.publish()
        response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": 2, "comment": "Comment only client"})
        self.assertEqual(response.json()["draft_score"], 80)
        self.assertEqual(self.save(score=None, version=3, comment="Only comment").status_code, 200)
        self.assertEqual(self.public()["score"], 80)
        self.publish(version=4)
        self.assertIsNone(self.public()["score"])
        self.assertEqual(self.max_points(None).status_code, 200)

    def test_new_submission_is_ungraded_and_old_history_keeps_score(self):
        self.max_points(); self.save(); self.publish()
        response = self.client.post("/assignments/3/submissions", headers=self.student, json={"content": "Resubmission"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.roster()["grading_status"], "ungraded")
        self.assertIsNone(self.roster()["score"])
        self.assertEqual(self.public()["score"], 80)

    def test_score_only_api_preserves_existing_comment(self):
        self.max_points(); self.save(comment="Keep comment")
        response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": 1, "score": 90, "max_points": 100})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["draft_comment"], "Keep comment")
        self.assertEqual(response.json()["draft_score"], 90)
        response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"version": 2})
        self.assertEqual(response.status_code, 422)

    def test_score_draft_needs_current_max_points_context(self):
        self.max_points()
        response = self.client.put("/submissions/1/feedback/draft", headers=self.teacher, json={"comment": None, "version": 0, "score": 80})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.save(max_points=50).status_code, 409)


if __name__ == "__main__":
    unittest.main()
