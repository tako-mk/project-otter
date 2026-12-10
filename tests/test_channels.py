import unittest

from sqlalchemy.orm import Session

import test_groups
from app.models import Assignment, Channel, File, GroupMember, Post, SubjectMember, Submission


class ChannelSettingsAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE public.channels SET name = '課題' WHERE id = 1")
            connection.exec_driver_sql("UPDATE public.channels SET name = '一般' WHERE id = 2")

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def delete_channel(self, channel_id, name, headers=None):
        return self.client.request("DELETE", f"/channels/{channel_id}", headers=headers or self.teacher, json={"confirm_name": name})

    def test_teacher_renames_chat_and_assignment_without_changing_identity(self):
        for channel_id in (1, 2):
            before = self.client.get(f"/channels/{channel_id}/settings", headers=self.teacher)
            self.assertEqual(before.status_code, 200, before.text)
            response = self.client.patch(f"/channels/{channel_id}", headers=self.teacher, json={"name": "  変更後  "})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["name"], "変更後")
            for field in ("id", "subject_id", "channel_type", "created_at"):
                self.assertEqual(response.json()[field], before.json()[field])
        channels = self.client.get("/subjects/1/channels", headers=self.student).json()
        self.assertEqual([channel["name"] for channel in channels], ["変更後", "変更後"])

    def test_authentication_and_teaching_membership_are_required(self):
        for method, path, body in (
            ("GET", "/channels/2/settings", None),
            ("PATCH", "/channels/2", {"name": "Forbidden"}),
            ("DELETE", "/channels/2", {"confirm_name": "一般"}),
        ):
            self.assertEqual(self.client.request(method, path, json=body).status_code, 401)
            for headers in (self.student, self.outsider):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403)
        with Session(self.engine) as session:
            session.add(GroupMember(group_id=1, user_id=4))
            session.commit()
        self.assertEqual(self.client.get("/channels/2/settings", headers=self.outsider).status_code, 403)
        with Session(self.engine) as session:
            session.add(SubjectMember(subject_id=1, user_id=4))
            session.commit()
        self.assertEqual(self.client.patch("/channels/2", headers=self.outsider, json={"name": "共同担当"}).status_code, 200)

    def test_invalid_names_and_identity_type_changes_are_rejected(self):
        for body in ({}, {"name": " "}, {"name": None}, {"name": "x" * 101}, {"name": "x", "channel_type": "assignment"}, {"name": "x", "subject_id": 2}, {"name": "x", "deleted_at": None}):
            self.assertEqual(self.client.patch("/channels/2", headers=self.teacher, json=body).status_code, 422)
        self.assertEqual(self.client.get("/channels/2/settings", headers=self.teacher).json()["name"], "一般")

    def test_delete_requires_latest_name_and_cannot_be_repeated(self):
        self.assertEqual(self.delete_channel(2, "wrong").status_code, 422)
        self.client.patch("/channels/2", headers=self.teacher, json={"name": "変更後"})
        self.assertEqual(self.delete_channel(2, "一般").status_code, 422)
        self.assertEqual(self.delete_channel(2, "変更後").status_code, 204)
        self.assertEqual(self.delete_channel(2, "変更後").status_code, 404)
        self.assertEqual(self.client.patch("/channels/2", headers=self.teacher, json={"name": "復元"}).status_code, 404)
        self.assertEqual(self.client.get("/channels/2/settings", headers=self.teacher).status_code, 404)

    def test_deleted_chat_hides_posts_and_blocks_edits_but_preserves_records(self):
        response = self.client.post("/channels/2/posts", headers=self.student, json={"content": "Keep history"})
        post_id = response.json()["id"]
        with Session(self.engine) as session:
            file = File(filename="post.txt", path="attachments/2/post", uploaded_by=2, post_id=post_id, is_public=False)
            session.add(file)
            session.flush()
            file_id = file.id
            session.commit()
        self.assertEqual(self.delete_channel(2, "一般").status_code, 204)
        for headers in (self.teacher, self.student):
            self.assertEqual(self.client.get("/channels/2/posts", headers=headers).status_code, 404)
            self.assertEqual(self.client.post("/channels/2/posts", headers=headers, json={"content": "x"}).status_code, 404)
        self.assertEqual(self.client.patch(f"/posts/{post_id}", headers=self.student, json={"content": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/posts/{post_id}", headers=self.student).status_code, 404)
        self.assertEqual([row["id"] for row in self.client.get("/subjects/1/channels", headers=self.student).json()], [1])
        self.assertEqual(self.client.get("/channels/1/assignments", headers=self.student).status_code, 200)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Channel, 2).deleted_at)
            self.assertEqual(session.get(Post, post_id).content, "Keep history")
            self.assertEqual(session.get(File, file_id).post_id, post_id)

    def test_deleted_assignment_blocks_tasks_submissions_and_file_download(self):
        with Session(self.engine) as session:
            file = File(filename="old.txt", path="attachments/2/submission", uploaded_by=2, submission_id=1, is_public=False)
            session.add(file)
            session.flush()
            file_id = file.id
            session.commit()
        self.assertEqual(self.delete_channel(1, "課題").status_code, 204)
        for headers in (self.teacher, self.student):
            for path in ("/channels/1/assignments", "/assignments/1", "/assignments/1/submissions/me", "/assignments/1/submissions", "/submissions/1/files", f"/files/{file_id}/download"):
                self.assertEqual(self.client.get(path, headers=headers).status_code, 404, path)
        self.assertEqual(self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/assignments/1/submissions", headers=self.student, json={"content": "x"}).status_code, 404)
        self.storage.signed_download_url.assert_not_called()
        self.assertEqual(self.client.get("/channels/2/posts", headers=self.student).status_code, 200)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Assignment, 1))
            self.assertIsNotNone(session.get(Submission, 1))
            self.assertEqual(session.get(File, file_id).submission_id, 1)

    def test_missing_orphan_deleted_subject_and_deleted_group_are_rejected(self):
        self.assertEqual(self.client.get("/channels/999/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.get("/channels/4/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.get("/channels/3/settings", headers=self.teacher).status_code, 403)
        self.assertEqual(self.client.request("DELETE", "/subjects/1", headers=self.teacher, json={"confirm_name": "Subject"}).status_code, 204)
        self.assertEqual(self.client.patch("/channels/2", headers=self.teacher, json={"name": "x"}).status_code, 404)
        self.assertEqual(self.delete_channel(2, "一般").status_code, 404)
        self.assertEqual(self.client.post("/subjects/1/channels", headers=self.teacher, json={"name": "x", "channel_type": "chat"}).status_code, 404)

    def test_last_channel_can_be_deleted_and_new_channel_created(self):
        self.assertEqual(self.delete_channel(1, "課題").status_code, 204)
        self.assertEqual(self.delete_channel(2, "一般").status_code, 204)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.teacher).json(), [])
        response = self.client.post("/subjects/1/channels", headers=self.teacher, json={"name": "再作成", "channel_type": "chat"})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual([row["id"] for row in self.client.get("/subjects/1/channels", headers=self.student).json()], [response.json()["id"]])

    def test_group_deletion_blocks_settings(self):
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Group"}).status_code, 204)
        self.assertEqual(self.client.get("/channels/2/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.delete_channel(2, "一般").status_code, 404)


if __name__ == "__main__":
    unittest.main()
