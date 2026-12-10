import unittest

from sqlalchemy import select
from sqlalchemy.orm import Session

import test_groups
from app.models import Assignment, File, Group, GroupMember, Post, Subject, SubjectMember, Submission, User
from app.models.group_invitation import GroupInvitation


class GroupSettingsAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def invite(self, **body):
        return test_groups.GroupAPITests.invite(self, **body)

    def test_settings_and_members_expose_only_management_fields(self):
        response = self.client.get("/groups/1/settings", headers=self.teacher)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["group"]["id"], 1)
        self.assertEqual({subject["id"] for subject in data["subjects"]}, {1, 2})
        self.assertEqual(data["active_child_count"], 0)
        self.assertEqual({member["user_id"] for member in data["members"]}, {1, 2, 3, 5})
        student = next(member for member in data["members"] if member["user_id"] == 2)
        self.assertEqual(student["subject_ids"], [1])
        self.assertEqual(set(student), {"user_id", "username", "user_type", "joined_at", "subject_ids"})
        self.assertEqual(self.client.get("/groups/1/members", headers=self.teacher).json(), data["members"])

    def test_rename_validates_payload_and_updates_visible_group(self):
        response = self.client.patch("/groups/1", headers=self.teacher, json={"name": "  新しいグループ名  "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "新しいグループ名")
        self.assertEqual(self.client.get("/groups", headers=self.student).json()[0]["name"], "新しいグループ名")
        for body in ({"name": " "}, {"name": "x" * 101}, {"name": "x", "parent_id": 999}):
            self.assertEqual(self.client.patch("/groups/1", headers=self.teacher, json=body).status_code, 422)

    def test_all_management_endpoints_require_member_teacher(self):
        endpoints = (
            ("GET", "/groups/1/settings", None),
            ("GET", "/groups/1/members", None),
            ("PATCH", "/groups/1", {"name": "Changed"}),
            ("PUT", "/groups/1/members/2/subjects", {"subject_ids": []}),
            ("DELETE", "/groups/1/members/2", None),
            ("DELETE", "/groups/1", {"confirm_name": "Group"}),
        )
        for method, path, body in endpoints:
            self.assertEqual(self.client.request(method, path, json=body).status_code, 401)
            for headers in (self.student, self.outsider):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403, (method, path))

    def test_subject_changes_are_scoped_and_do_not_change_account_role(self):
        with Session(self.engine) as session:
            other = Group(name="Other")
            session.add(other)
            session.flush()
            other_subject = Subject(group_id=other.id, name="Unrelated")
            session.add(other_subject)
            session.flush()
            outside_id = other_subject.id
            session.add(SubjectMember(subject_id=outside_id, user_id=2))
            session.commit()
        response = self.client.put("/groups/1/members/2/subjects", headers=self.teacher, json={"subject_ids": [2, 2]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["subject_ids"], [2])
        self.assertEqual(response.json()["user_type"], "student")
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get("/subjects/2/channels", headers=self.student).status_code, 200)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.scalar(select(SubjectMember.id).where(SubjectMember.user_id == 2, SubjectMember.subject_id == outside_id)))
        self.assertEqual(self.client.put("/groups/1/members/2/subjects", headers=self.teacher, json={"subject_ids": [outside_id]}).status_code, 422)
        self.assertEqual(self.client.put("/groups/1/members/4/subjects", headers=self.teacher, json={"subject_ids": []}).status_code, 404)
        self.assertEqual(self.client.put("/groups/1/members/2/subjects", headers=self.teacher, json={"subject_ids": [], "user_type": "teacher"}).status_code, 422)

    def test_removal_clears_group_subjects_and_keeps_history_account_and_child_membership(self):
        with Session(self.engine) as session:
            child = Group(name="Child", parent_id=1)
            session.add(child)
            session.flush()
            child_id = child.id
            subject = Subject(group_id=child.id, name="Child subject")
            session.add(subject)
            session.flush()
            child_subject_id = subject.id
            session.add_all([
                GroupMember(group_id=child.id, user_id=2),
                SubjectMember(subject_id=subject.id, user_id=2),
                GroupMember(group_id=1, user_id=2),  # Existing duplicate membership.
                Post(channel_id=2, user_id=2, content="Keep this history"),
                Submission(assignment_id=1, student_id=2, content="Keep submission"),
            ])
            session.commit()
        response = self.client.delete("/groups/1/members/2", headers=self.teacher)
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.client.get("/groups/1/subjects", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.student).status_code, 403)
        self.assertEqual(self.client.get(f"/subjects/{child_subject_id}/channels", headers=self.student).status_code, 200)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(User, 2))
            self.assertIsNotNone(session.scalar(select(Post.id).where(Post.content == "Keep this history")))
            self.assertIsNotNone(session.scalar(select(Submission.id).where(Submission.content == "Keep submission")))
            self.assertIsNone(session.scalar(select(GroupMember.id).where(GroupMember.group_id == 1, GroupMember.user_id == 2)))
            self.assertIsNotNone(session.scalar(select(GroupMember.id).where(GroupMember.group_id == child_id, GroupMember.user_id == 2)))

    def test_last_teacher_protection_and_removed_teacher_invites(self):
        self.assertEqual(self.client.delete("/groups/1/members/1", headers=self.teacher).status_code, 409)
        invitation = self.invite()
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.outsider, json={"code": invitation["code"]}).status_code, 200)
        response = self.client.delete("/groups/1/members/1", headers=self.outsider)
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.client.get("/groups/1/settings", headers=self.teacher).status_code, 403)
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.new_student, json={"code": invitation["code"]}).status_code, 410)
        self.assertEqual(self.client.delete("/groups/1/members/4", headers=self.outsider).status_code, 409)

    def test_delete_requires_current_name_and_blocks_active_children(self):
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "wrong"}).status_code, 422)
        self.client.patch("/groups/1", headers=self.teacher, json={"name": "Renamed"})
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Group"}).status_code, 422)
        child = self.client.post("/groups", headers=self.teacher, json={"name": "Child", "parent_id": 1}).json()
        self.assertEqual(self.client.get("/groups/1/settings", headers=self.teacher).json()["active_child_count"], 1)
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Renamed"}).status_code, 409)
        self.assertEqual(self.client.request("DELETE", f"/groups/{child['id']}", headers=self.teacher, json={"confirm_name": "Child"}).status_code, 204)
        self.assertEqual(self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Renamed"}).status_code, 204)

    def test_deleted_group_is_inaccessible_but_history_is_preserved(self):
        invitation = self.invite()
        with Session(self.engine) as session:
            file = File(filename="history.txt", path="attachments/2/history", uploaded_by=2, submission_id=1, is_public=False)
            session.add(file)
            session.flush()
            file_id = file.id
            session.commit()
        response = self.client.request("DELETE", "/groups/1", headers=self.teacher, json={"confirm_name": "Group"})
        self.assertEqual(response.status_code, 204, response.text)
        for headers in (self.teacher, self.student):
            self.assertEqual(self.client.get("/groups", headers=headers).json(), [])
            self.assertEqual(self.client.get("/groups/1/subjects", headers=headers).status_code, 404)
            for path in ("/subjects/1/channels", "/channels/2/posts", "/channels/1/assignments", "/assignments/1", "/assignments/1/submissions/me", "/submissions/1/files"):
                self.assertEqual(self.client.get(path, headers=headers).status_code, 403, path)
        self.assertEqual(self.client.get(f"/files/{file_id}/download", headers=self.student).status_code, 403)
        self.storage.signed_download_url.assert_not_called()
        for path in ("/groups/1/settings", "/groups/1/members", "/groups/1/invitations"):
            self.assertEqual(self.client.get(path, headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.new_student, json={"code": invitation["code"]}).status_code, 404)
        self.assertEqual(self.client.post("/group-invitations/preview", headers=self.new_student, json={"code": invitation["code"]}).status_code, 410)
        self.assertEqual(self.client.post("/groups", headers=self.teacher, json={"name": "Child", "parent_id": 1}).status_code, 404)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(Group, 1).deleted_at)
            self.assertIsNotNone(session.get(Assignment, 1))
            self.assertIsNotNone(session.get(Submission, 1))
            self.assertIsNotNone(session.get(GroupInvitation, invitation["id"]).revoked_at)

    def test_missing_member_and_group(self):
        self.assertEqual(self.client.delete("/groups/1/members/999", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.get("/groups/999/settings", headers=self.teacher).status_code, 404)
        self.assertEqual(self.client.patch("/groups/999", headers=self.teacher, json={"name": "x"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
