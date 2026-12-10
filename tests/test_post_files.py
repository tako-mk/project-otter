import unittest
from sqlalchemy.orm import Session
from app.models import File, Post, Submission
import test_groups


class PostFilesAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def upload(self, headers=None, name="report.pdf"):
        response = self.client.post("/files/upload", headers=headers or self.student, files={"files": (name, b"content", "application/pdf")})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()[0]

    def post(self, ids, content=None, headers=None):
        return self.client.post("/channels/2/posts", headers=headers or self.student, json={"content": content, "file_ids": ids})

    def download(self, file_id, headers=None):
        return self.client.get(f"/files/{file_id}/download", headers=headers or self.student)

    def test_teacher_and_student_can_post_attachments_and_members_download(self):
        for headers in (self.teacher, self.student):
            file = self.upload(headers)
            response = self.post([file["id"]], headers=headers)
            self.assertEqual(response.status_code, 201, response.text)
            post = response.json()
            self.assertIsNone(post["content"])
            self.assertEqual(post["files"][0]["post_id"], post["id"])
            for member in (self.teacher, self.student, self.other_student):
                response = self.download(file["id"], member)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(self.download(file["id"], self.outsider).status_code, 403)
        posts = self.client.get("/channels/2/posts", headers=self.other_student).json()
        self.assertEqual(len(posts), 2)
        self.assertTrue(all(post["files"] for post in posts))

    def test_edit_replaces_attachments_preserves_when_omitted_and_detaches_privately(self):
        first, second = self.upload(), self.upload(name="second.pdf")
        post = self.post([first["id"]], content="Original").json()
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "Edited"})
        self.assertEqual([f["id"] for f in response.json()["files"]], [first["id"]])
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"file_ids": [second["id"]]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["content"], "Edited")
        self.assertEqual([f["id"] for f in response.json()["files"]], [second["id"]])
        self.assertEqual(self.download(first["id"], self.teacher).status_code, 403)
        self.assertEqual(self.download(first["id"]).status_code, 200)
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"file_ids": []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["files"], [])
        self.storage.remove.assert_not_called()

    def test_file_only_edit_cannot_remove_last_file_without_content(self):
        file = self.upload()
        post = self.post([file["id"]]).json()
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"file_ids": []})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/channels/2/posts", headers=self.student).json()[0]["files"][0]["id"], file["id"])
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "Text", "file_ids": []})
        self.assertEqual(response.status_code, 200)

    def test_others_cannot_claim_uploads_and_existing_links_cannot_be_stolen(self):
        file = self.upload(self.other_student)
        self.assertEqual(self.post([file["id"]]).status_code, 403)
        own_file = self.upload()
        post = self.post([own_file["id"]]).json()
        self.assertEqual(self.post([own_file["id"]]).status_code, 409)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.teacher, json={"file_ids": []}).status_code, 403)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.other_student, json={"file_ids": []}).status_code, 403)

    def test_submission_files_cannot_be_used_and_failed_claim_rolls_back(self):
        file = self.upload()
        response = self.client.post("/assignments/3/submissions", headers=self.student, json={"file_ids": [file["id"]]})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.post([file["id"]]).status_code, 409)
        draft = self.upload()
        self.assertEqual(self.post([draft["id"], 9999]).status_code, 404)
        with Session(self.engine) as db:
            self.assertEqual(db.query(Post).count(), 0)
            self.assertIsNone(db.get(File, draft["id"]).post_id)
        self.assertEqual(self.client.get("/notifications/summary", headers=self.teacher).json()["unread_count"], 0)

    def test_deleted_post_and_ancestors_block_download_even_for_author(self):
        file = self.upload()
        post = self.post([file["id"]]).json()
        self.client.delete(f"/posts/{post['id']}", headers=self.student)
        for headers in (self.student, self.teacher, self.other_student):
            self.assertEqual(self.download(file["id"], headers).status_code, 404)
        with Session(self.engine) as db:
            self.assertEqual(db.get(File, file["id"]).post_id, post["id"])
        for table in ("channels", "subjects", "groups"):
            fresh_file = self.upload()
            fresh_post = self.post([fresh_file["id"]]).json()
            with self.engine.begin() as db:
                db.exec_driver_sql(f"UPDATE public.{table} SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (2 if table == "channels" else 1,))
            self.assertIn(self.download(fresh_file["id"]).status_code, (403, 404))
            with self.engine.begin() as db:
                db.exec_driver_sql(f"UPDATE public.{table} SET deleted_at = NULL")

    def test_removed_member_and_draft_privacy(self):
        file = self.upload()
        self.assertEqual(self.download(file["id"], self.other_student).status_code, 403)
        self.post([file["id"]])
        self.client.delete("/groups/1/members/2", headers=self.teacher)
        self.assertEqual(self.download(file["id"]).status_code, 403)
        self.assertEqual(self.download(file["id"], self.teacher).status_code, 200)

    def test_payload_validation_and_attachment_limits(self):
        file = self.upload()
        for body in ({}, {"content": None}, {"file_ids": []}, {"file_ids": [file["id"], file["id"]]}, {"file_ids": [0]}, {"file_ids": list(range(1, 12))}, {"file_ids": [file["id"]], "user_id": 3}):
            response = self.client.post("/channels/2/posts", headers=self.student, json=body)
            self.assertEqual(response.status_code, 422, response.text)
        post = self.post([file["id"]]).json()
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"file_ids": None}).status_code, 422)
        self.assertEqual(self.client.get(f"/files/{file['id']}/download").status_code, 401)


if __name__ == "__main__":
    unittest.main()
