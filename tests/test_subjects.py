import unittest

from sqlalchemy import select
from sqlalchemy.orm import Session

import test_groups
from app.models import Assignment, File, Group, GroupMember, Post, Subject, SubjectMember, Submission


class SubjectAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def invite(self, **body):
        return test_groups.GroupAPITests.invite(self, **body)

    def test_create_subject_with_selected_members_and_general_channel(self):
        response = self.client.post("/groups/1/subjects", headers=self.teacher, json={"name": "  数学  ", "user_ids": [1, 2, 3, 3]})
        self.assertEqual(response.status_code, 201, response.text)
        subject = response.json()
        self.assertEqual(subject["name"], "数学")
        for headers in (self.teacher, self.student, self.other_student):
            channels = self.client.get(f"/subjects/{subject['id']}/channels", headers=headers)
            self.assertEqual(channels.status_code, 200)
            self.assertEqual([(channel["name"], channel["channel_type"]) for channel in channels.json()], [("一般", "chat")])
        settings = self.client.get(f"/subjects/{subject['id']}/settings", headers=self.teacher).json()
        self.assertEqual(settings["member_ids"], [1, 2, 3])
        self.assertNotIn("email", settings["group_members"][0])
        with Session(self.engine) as session:
            self.assertEqual(len(session.scalars(select(SubjectMember).where(SubjectMember.subject_id == subject["id"])).all()), 3)

    def test_creation_defaults_to_creator_and_excludes_other_members(self):
        response = self.client.post("/groups/1/subjects", headers=self.teacher, json={"name": "英語"})
        self.assertEqual(response.status_code, 201)
        subject_id = response.json()["id"]
        self.assertEqual(self.client.get(f"/subjects/{subject_id}/settings", headers=self.teacher).json()["member_ids"], [1])
        self.assertEqual(self.client.get(f"/subjects/{subject_id}/channels", headers=self.student).status_code, 403)

    def test_creation_rejects_invalid_names_nonmembers_and_no_teacher(self):
        for body in ({"name": " "}, {"name": "x" * 101}, {"name": "x", "user_ids": []}, {"name": "x", "user_ids": [2, 3]}, {"name": "x", "user_ids": [1, 4]}, {"name": "x", "user_ids": [1, 6]}, {"name": "x", "group_id": 999}):
            self.assertEqual(self.client.post("/groups/1/subjects", headers=self.teacher, json=body).status_code, 422, body)

    def test_all_management_endpoints_require_member_teacher(self):
        routes = (
            ("GET", "/groups/1/subjects/manage", None),
            ("POST", "/groups/1/subjects", {"name": "x"}),
            ("GET", "/subjects/1/settings", None),
            ("PATCH", "/subjects/1", {"name": "x"}),
            ("PUT", "/subjects/1/members", {"user_ids": [1, 2]}),
            ("DELETE", "/subjects/1", {"confirm_name": "Subject"}),
        )
        for method, path, body in routes:
            self.assertEqual(self.client.request(method, path, json=body).status_code, 401)
            for headers in (self.student, self.outsider):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403, (method, path))

    def test_group_teacher_can_manage_subject_without_seeing_its_channels(self):
        with Session(self.engine) as session:
            session.add(GroupMember(group_id=1, user_id=4))
            session.commit()
        response = self.client.post("/groups/1/subjects", headers=self.teacher, json={"name": "担当外の教科", "user_ids": [4]})
        self.assertEqual(response.status_code, 201, response.text)
        subject_id = response.json()["id"]
        self.assertEqual(self.client.get(f"/subjects/{subject_id}/channels", headers=self.teacher).status_code, 403)
        self.assertNotIn(subject_id, [subject["id"] for subject in self.client.get("/groups/1/subjects", headers=self.teacher).json()])
        self.assertIn(subject_id, [subject["id"] for subject in self.client.get("/groups/1/subjects/manage", headers=self.teacher).json()])
        self.assertEqual(self.client.get(f"/subjects/{subject_id}/settings", headers=self.teacher).status_code, 200)
        self.assertEqual(self.client.patch(f"/subjects/{subject_id}", headers=self.teacher, json={"name": "変更"}).status_code, 200)

    def test_rename_updates_names_and_validates_data(self):
        response = self.client.patch("/subjects/1", headers=self.teacher, json={"name": "  新しい教科名  "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "新しい教科名")
        self.assertEqual(self.client.get("/groups/1/subjects", headers=self.student).json()[0]["name"], "新しい教科名")
        self.assertEqual(self.client.patch("/subjects/1", headers=self.teacher, json={"name": " "}).status_code, 422)
        self.assertEqual(self.client.patch("/subjects/1", headers=self.teacher, json={"name": "x", "group_id": 2}).status_code, 422)

    def test_member_changes_revoke_access_and_preserve_group_and_history(self):
        with Session(self.engine) as session:
            session.add(Post(channel_id=2, user_id=2, content="Keep old post"))
            session.commit()
        response = self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": [1, 3]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["member_ids"], [1, 3])
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get("/channels/2/posts", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get("/assignments/1", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.other_student).status_code, 200)
        self.assertEqual(self.client.get("/groups", headers=self.student).json()[0]["id"], 1)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.scalar(select(Post.id).where(Post.content == "Keep old post")))
            self.assertIsNotNone(session.get(Submission, 1))

    def test_participant_updates_cannot_add_outsiders_or_remove_all_teachers(self):
        for ids in ([2], [1, 4], [1, 999]):
            self.assertEqual(self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": ids}).status_code, 422)
        self.assertEqual(self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": [1], "user_type": "teacher"}).status_code, 422)
        self.assertEqual(self.client.get("/subjects/1/settings", headers=self.teacher).json()["member_ids"], [1, 2, 3])

    def test_group_member_management_also_preserves_last_subject_teacher(self):
        with Session(self.engine) as session:
            session.add(GroupMember(group_id=1, user_id=4))
            session.commit()
        self.assertEqual(self.client.put("/groups/1/members/1/subjects", headers=self.teacher, json={"subject_ids": []}).status_code, 409)
        self.assertEqual(self.client.delete("/groups/1/members/1", headers=self.outsider).status_code, 409)
        self.assertEqual(self.client.put("/subjects/1/members", headers=self.teacher, json={"user_ids": [1, 4, 2]}).status_code, 200)
        self.assertEqual(self.client.put("/groups/1/members/1/subjects", headers=self.teacher, json={"subject_ids": []}).status_code, 200)
        self.assertEqual(self.client.delete("/groups/1/members/1", headers=self.outsider).status_code, 204)

    def test_delete_preserves_records_but_blocks_content_files_and_invites(self):
        invitation = self.invite(subject_ids=[1])
        with Session(self.engine) as session:
            file = File(filename="old.txt", path="attachments/2/old", uploaded_by=2, submission_id=1, is_public=False)
            session.add(file)
            session.flush()
            file_id = file.id
            session.commit()
        self.assertEqual(self.client.request("DELETE", "/subjects/1", headers=self.teacher, json={"confirm_name": "wrong"}).status_code, 422)
        self.assertEqual(self.client.request("DELETE", "/subjects/1", headers=self.teacher, json={"confirm_name": "Subject"}).status_code, 204)
        for headers in (self.teacher, self.student):
            for path in ("/subjects/1/channels", "/channels/2/posts", "/assignments/1", "/submissions/1/files", f"/files/{file_id}/download"):
                self.assertEqual(self.client.get(path, headers=headers).status_code, 404, path)
        self.storage.signed_download_url.assert_not_called()
        self.assertEqual(self.client.get("/groups/1/subjects", headers=self.teacher).json(), [])
        self.assertNotIn(1, [subject["id"] for subject in self.client.get("/groups/1/subjects/manage", headers=self.teacher).json()])
        self.assertNotIn(1, [subject["id"] for subject in self.client.get("/groups/1/settings", headers=self.teacher).json()["subjects"]])
        self.assertEqual(self.client.get("/groups/1/members", headers=self.teacher).json()[0]["subject_ids"], [])
        preview = self.client.post("/group-invitations/preview", headers=self.new_student, json={"code": invitation["code"]})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["subjects"], [])
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.new_student, json={"code": invitation["code"]}).status_code, 200)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.new_student).status_code, 404)
        self.assertEqual(self.client.post("/groups/1/invitations", headers=self.teacher, json={"subject_ids": [1]}).status_code, 403)
        self.assertEqual(self.client.get("/subjects/1/settings", headers=self.teacher).status_code, 404)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Subject, 1).deleted_at)
            self.assertIsNotNone(session.get(Assignment, 1))
            self.assertIsNotNone(session.get(Submission, 1))
            self.assertIsNotNone(session.get(File, file_id))

    def test_missing_subject_and_deleted_group_are_rejected(self):
        self.assertEqual(self.client.get("/subjects/999/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.post("/groups/999/subjects", headers=self.teacher, json={"name": "x"}).status_code, 404)
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Group"}).status_code, 204)
        self.assertEqual(self.client.get("/subjects/1/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.patch("/subjects/1", headers=self.teacher, json={"name": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/groups/1/subjects", headers=self.teacher, json={"name": "x"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
