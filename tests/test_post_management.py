import unittest

from sqlalchemy.orm import Session

import test_groups
from app.models import File, GroupMember, Post


class PostManagementAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def create_post(self, headers=None):
        response = self.client.post("/channels/2/posts", headers=headers or self.student, json={"content": "Original"})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_author_edits_content_and_preserves_original_identity(self):
        post = self.create_post()
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "  Edited\nSecond line  "})
        self.assertEqual(response.status_code, 200, response.text)
        edited = response.json()
        self.assertEqual(edited["content"], "Edited\nSecond line")
        self.assertTrue(edited["is_update"])
        for key in ("id", "user_id", "channel_id", "created_at", "username"):
            self.assertEqual(edited[key], post[key])
        self.assertEqual(self.client.get("/channels/2/posts", headers=self.teacher).json(), [edited])

    def test_other_students_and_teachers_cannot_modify_another_authors_post(self):
        post = self.create_post()
        for headers in (self.other_student, self.teacher, self.outsider):
            self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=headers, json={"content": "Forbidden"}).status_code, 403)
            self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=headers).status_code, 403)
        with Session(self.engine) as session:
            stored = session.get(Post, post["id"])
            self.assertEqual(stored.content, "Original")
            self.assertIsNone(stored.deleted_at)

    def test_deletion_hides_post_and_retains_attachment_records(self):
        post = self.create_post()
        with Session(self.engine) as session:
            file = File(filename="old.txt", path="attachments/2/old-post", uploaded_by=2, post_id=post["id"], is_public=False)
            session.add(file)
            session.flush()
            file_id = file.id
            session.commit()
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.student).status_code, 204)
        for headers in (self.student, self.teacher, self.other_student):
            self.assertEqual(self.client.get("/channels/2/posts", headers=headers).json(), [])
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "Restore"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.student).status_code, 404)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Post, post["id"]).deleted_at)
            self.assertEqual(session.get(Post, post["id"]).content, "Original")
            self.assertEqual(session.get(File, file_id).post_id, post["id"])

    def test_unauthenticated_requests_and_invalid_or_spoofed_payloads(self):
        post = self.create_post()
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", json={"content": "x"}).status_code, 401)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}").status_code, 401)
        for body in ({}, {"content": " \n\t"}, {"content": None}, {"content": "x", "user_id": 3}, {"content": "x", "channel_id": 1}, {"content": "x", "is_update": False}, {"content": "x", "deleted_at": None}):
            self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json=body).status_code, 422)

    def test_author_loses_edit_and_delete_access_when_removed_from_group(self):
        post = self.create_post()
        self.assertEqual(self.client.delete("/groups/1/members/2", headers=self.teacher).status_code, 204)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.student).status_code, 403)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(Post, post["id"]).deleted_at)

    def test_deleted_subject_blocks_post_edits_and_deletions(self):
        post = self.create_post()
        self.assertEqual(self.client.request("DELETE", "/subjects/1", headers=self.teacher, json={"confirm_name": "Subject"}).status_code, 204)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.student).status_code, 404)

    def test_deleted_group_blocks_post_edits_and_deletions(self):
        post = self.create_post()
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Group"}).status_code, 204)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.student).status_code, 403)

    def test_missing_author_channel_and_wrong_channel_type_are_rejected(self):
        with Session(self.engine) as session:
            rows = [Post(channel_id=2, user_id=None, content="Legacy"), Post(channel_id=None, user_id=2, content="Orphan"), Post(channel_id=1, user_id=2, content="Wrong type")]
            session.add_all(rows)
            session.flush()
            ids = [post.id for post in rows]
            session.commit()
        for post_id, expected in zip(ids + [999], [403, 404, 409, 404]):
            self.assertEqual(self.client.patch(f"/posts/{post_id}", headers=self.student, json={"content": "x"}).status_code, expected)
            self.assertEqual(self.client.delete(f"/posts/{post_id}", headers=self.student).status_code, expected)

    def test_teacher_can_manage_own_post(self):
        post = self.create_post(self.teacher)
        self.assertEqual(self.client.patch(f"/posts/{post['id']}", headers=self.teacher, json={"content": "Teacher revised"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}", headers=self.teacher).status_code, 204)


if __name__ == "__main__":
    unittest.main()
