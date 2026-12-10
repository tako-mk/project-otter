from datetime import datetime, timedelta, timezone
import hashlib
import unittest

from sqlalchemy import select, text
from sqlalchemy.orm import Session

import test_assignments
from app.models import Group, GroupMember, SubjectMember
from app.models.group_invitation import GroupInvitation
from app.security import create_access_token


class GroupAPITests(unittest.TestCase):
    def setUp(self):
        test_assignments.AssignmentAPITests.setUp(self)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("""CREATE TABLE public.group_invitations (
                id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, created_by INTEGER NOT NULL,
                code_hash TEXT NOT NULL UNIQUE, expires_at DATETIME NOT NULL, revoked_at DATETIME,
                created_at DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'))
            )""")
            connection.exec_driver_sql("""CREATE TABLE public.group_invitation_subjects (
                invitation_id INTEGER NOT NULL, subject_id INTEGER NOT NULL,
                PRIMARY KEY (invitation_id, subject_id)
            )""")
        self.outsider = {"Authorization": f"Bearer {create_access_token(4)}"}
        self.new_student = {"Authorization": f"Bearer {create_access_token(6)}"}

    def tearDown(self):
        test_assignments.AssignmentAPITests.tearDown(self)

    def invite(self, **body):
        response = self.client.post("/groups/1/invitations", headers=self.teacher, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_create_group_has_usable_workspace_and_creator_membership(self):
        response = self.client.post("/groups", headers=self.teacher, json={"name": "  新しいクラス  "})
        self.assertEqual(response.status_code, 201, response.text)
        group = response.json()
        self.assertEqual(group["name"], "新しいクラス")
        self.assertIsNone(group["parent_id"])
        self.assertIn(group, self.client.get("/groups", headers=self.teacher).json())
        subjects = self.client.get(f"/groups/{group['id']}/subjects", headers=self.teacher).json()
        self.assertEqual([s["name"] for s in subjects], ["全体"])
        channels = self.client.get(f"/subjects/{subjects[0]['id']}/channels", headers=self.teacher).json()
        self.assertEqual([(c["name"], c["channel_type"]) for c in channels], [("一般", "chat")])
        self.assertEqual(self.client.get(f"/channels/{channels[0]['id']}/posts", headers=self.teacher).status_code, 200)
        self.assertNotIn(group, self.client.get("/groups", headers=self.student).json())

    def test_create_group_rejects_students_invalid_data_and_foreign_parent(self):
        self.assertEqual(self.client.post("/groups", headers=self.student, json={"name": "x"}).status_code, 403)
        for body in ({"name": " "}, {"name": "x" * 101}, {"name": "x", "parent_id": 0}, {"name": "x", "user_id": 2}):
            self.assertEqual(self.client.post("/groups", headers=self.teacher, json=body).status_code, 422)
        self.assertEqual(self.client.post("/groups", headers=self.outsider, json={"name": "x", "parent_id": 1}).status_code, 403)
        self.assertEqual(self.client.post("/groups", headers=self.teacher, json={"name": "x", "parent_id": 999}).status_code, 404)
        child = self.client.post("/groups", headers=self.teacher, json={"name": "子グループ", "parent_id": 1})
        self.assertEqual(child.status_code, 201)
        self.assertEqual(child.json()["parent_id"], 1)
        self.assertEqual(self.client.get(f"/groups/{child.json()['id']}/subjects", headers=self.student).status_code, 403)

    def test_invitation_is_hashed_and_scoped_to_inviter_subjects(self):
        invitation = self.invite()
        self.assertEqual(invitation["subject_ids"], [1])
        with Session(self.engine) as session:
            stored = session.get(GroupInvitation, invitation["id"])
            self.assertEqual(stored.code_hash, hashlib.sha256(invitation["code"].encode()).hexdigest())
            self.assertNotEqual(stored.code_hash, invitation["code"])
        listing = self.client.get("/groups/1/invitations", headers=self.teacher)
        self.assertEqual(listing.status_code, 200)
        self.assertNotIn("code", listing.json()[0])
        self.assertNotIn("code_hash", listing.json()[0])
        preview = self.client.post("/group-invitations/preview", headers=self.new_student, json={"code": invitation["code"]})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertFalse(preview.json()["already_member"])
        self.assertEqual([s["id"] for s in preview.json()["subjects"]], [1])
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(GroupMember.id).where(GroupMember.user_id == 6)))

    def test_invite_can_only_grant_own_subjects_in_this_group(self):
        for ids in ([2], [999], [1, 2]):
            response = self.client.post("/groups/1/invitations", headers=self.teacher, json={"subject_ids": ids})
            self.assertEqual(response.status_code, 403)
        invitation = self.invite(subject_ids=[1, 1])
        self.assertEqual(invitation["subject_ids"], [1])
        for days in (0, 31):
            self.assertEqual(self.client.post("/groups/1/invitations", headers=self.teacher, json={"expires_in_days": days}).status_code, 422)

    def test_invite_management_requires_member_teacher(self):
        invitation = self.invite()
        for headers in (self.student, self.outsider):
            for method, path, body in (
                ("GET", "/groups/1/invitations", None),
                ("POST", "/groups/1/invitations", {}),
                ("DELETE", f"/groups/1/invitations/{invitation['id']}", None),
            ):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403)

    def test_join_grants_scoped_access_and_is_idempotent(self):
        invitation = self.invite()
        body = {"code": invitation["code"]}
        for expected_member in (False, True):
            response = self.client.post("/group-invitations/join", headers=self.new_student, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIs(response.json()["already_member"], expected_member)
        with Session(self.engine) as session:
            self.assertEqual(len(session.scalars(select(GroupMember).where(GroupMember.user_id == 6)).all()), 1)
            self.assertEqual(len(session.scalars(select(SubjectMember).where(SubjectMember.user_id == 6, SubjectMember.subject_id == 1)).all()), 1)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.new_student).status_code, 200)
        self.assertEqual(self.client.get("/subjects/2/channels", headers=self.new_student).status_code, 403)
        # A reusable invitation allows another account to join, too.
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.outsider, json=body).status_code, 200)

    def test_group_only_invitation_does_not_enroll_in_any_subject(self):
        invitation = self.invite(subject_ids=[])
        response = self.client.post("/group-invitations/join", headers=self.outsider, json={"code": invitation["code"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/groups/1/subjects", headers=self.outsider).json(), [])
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.outsider).status_code, 403)

    def test_existing_group_member_can_accept_scoped_subject_invitation(self):
        invitation = self.invite()
        existing_without_subject = {"Authorization": f"Bearer {create_access_token(5)}"}
        response = self.client.post("/group-invitations/join", headers=existing_without_subject, json={"code": invitation["code"]})
        self.assertTrue(response.json()["already_member"])
        self.assertEqual(self.client.get("/subjects/1/channels", headers=existing_without_subject).status_code, 200)

    def test_expired_revoked_and_unknown_invites_never_add_members(self):
        expired = self.invite()
        revoked = self.invite()
        with Session(self.engine) as session:
            session.get(GroupInvitation, expired["id"]).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
        self.assertEqual(self.client.delete(f"/groups/1/invitations/{revoked['id']}", headers=self.teacher).status_code, 204)
        for invitation in (expired, revoked):
            for path in ("preview", "join"):
                self.assertEqual(self.client.post("/group-invitations/" + path, headers=self.outsider, json={"code": invitation["code"]}).status_code, 410)
        for path in ("preview", "join"):
            self.assertEqual(self.client.post("/group-invitations/" + path, headers=self.outsider, json={"code": "x" * 32}).status_code, 404)
        self.assertEqual(self.client.get("/groups/1/invitations", headers=self.teacher).json(), [])
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(GroupMember.id).where(GroupMember.user_id == 4)))

    def test_revocation_is_group_scoped_and_keeps_joined_members(self):
        invitation = self.invite()
        self.client.post("/group-invitations/join", headers=self.outsider, json={"code": invitation["code"]})
        other = self.client.post("/groups", headers=self.teacher, json={"name": "別グループ"}).json()
        self.assertEqual(self.client.delete(f"/groups/{other['id']}/invitations/{invitation['id']}", headers=self.teacher).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.client.delete(f"/groups/1/invitations/{invitation['id']}", headers=self.teacher).status_code, 204)
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.outsider).status_code, 200)

    def test_authentication_and_identity_spoofing(self):
        invitation = self.invite()
        for method, path, body in (
            ("POST", "/groups", {"name": "x"}),
            ("GET", "/groups/1/invitations", None),
            ("POST", "/groups/1/invitations", {}),
            ("DELETE", f"/groups/1/invitations/{invitation['id']}", None),
            ("POST", "/group-invitations/preview", {"code": invitation["code"]}),
            ("POST", "/group-invitations/join", {"code": invitation["code"]}),
        ):
            self.assertEqual(self.client.request(method, path, json=body).status_code, 401)
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.student, json={"code": invitation["code"], "user_id": 4}).status_code, 422)
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.student, json={"code": "bad code"}).status_code, 422)

    def test_frontend_always_uses_current_assets(self):
        response = self.client.get("/ui")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertRegex(response.text, r"/ui/assets/app\.js\?v=[a-f0-9]{12}")
        self.assertRegex(response.text, r"/ui/assets/styles\.css\?v=[a-f0-9]{12}")


if __name__ == "__main__":
    unittest.main()
