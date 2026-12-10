from datetime import datetime, timezone
import unittest

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import test_groups
from app.models import Group, GroupMember, SubjectMember, User
from app.security import create_access_token


class ParentGroupMembershipAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)
        with Session(self.engine) as session:
            session.add(User(id=7, username="New student", email="parent-student@example.invalid", password_hash="unused", user_type="student"))
            session.commit()
        self.new_member = {"Authorization": "Bearer " + create_access_token(7)}

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def child(self, name, parent_id=1):
        response = self.client.post("/groups", headers=self.teacher, json={"name": name, "parent_id": parent_id})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def invite(self, group_id, subjects=None):
        body = {} if subjects is None else {"subject_ids": subjects}
        response = self.client.post(f"/groups/{group_id}/invitations", headers=self.teacher, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def memberships(self):
        with Session(self.engine) as session:
            return session.scalars(select(GroupMember.group_id).where(GroupMember.user_id == 7).order_by(GroupMember.group_id)).all()

    def test_preview_discloses_ancestors_without_joining(self):
        child = self.child("Child")
        grandchild = self.child("Grandchild", child["id"])
        invite = self.invite(grandchild["id"])
        response = self.client.post("/group-invitations/preview", headers=self.new_member, json={"code": invite["code"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([group["id"] for group in response.json()["ancestor_groups"]], [1, child["id"]])
        self.assertEqual(response.json()["group"]["id"], grandchild["id"])
        self.assertEqual(self.memberships(), [])

    def test_join_grandchild_adds_all_ancestors_without_parent_subjects(self):
        child = self.child("Child")
        grandchild = self.child("Grandchild", child["id"])
        sibling = self.child("Sibling")
        invite = self.invite(grandchild["id"])
        response = self.client.post("/group-invitations/join", headers=self.new_member, json={"code": invite["code"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["already_member"])
        self.assertEqual(self.memberships(), [1, child["id"], grandchild["id"]])
        self.assertNotIn(sibling["id"], self.memberships())
        self.assertEqual(self.client.get("/groups/1/subjects", headers=self.new_member).json(), [])
        self.assertEqual(self.client.get(f"/groups/{child['id']}/subjects", headers=self.new_member).json(), [])
        self.assertEqual(self.client.get("/subjects/1/channels", headers=self.new_member).status_code, 403)
        self.assertEqual(len(self.client.get(f"/groups/{grandchild['id']}/subjects", headers=self.new_member).json()), 1)

    def test_repeated_and_sibling_joins_do_not_duplicate_parents(self):
        a = self.child("A")
        b = self.child("B")
        invite_a = self.invite(a["id"], [])
        invite_b = self.invite(b["id"], [])
        for invite, already in ((invite_a, False), (invite_a, True), (invite_b, False), (invite_b, True)):
            response = self.client.post("/group-invitations/join", headers=self.new_member, json={"code": invite["code"]})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIs(response.json()["already_member"], already)
        self.assertEqual(self.memberships(), [1, a["id"], b["id"]])
        with Session(self.engine) as session:
            self.assertEqual(session.scalars(select(SubjectMember).where(SubjectMember.user_id == 7)).all(), [])

    def test_rejoining_existing_child_repairs_missing_ancestors(self):
        child = self.child("Child")
        invite = self.invite(child["id"], [])
        with Session(self.engine) as session:
            session.add(GroupMember(group_id=child["id"], user_id=7))
            session.commit()
        response = self.client.post("/group-invitations/join", headers=self.new_member, json={"code": invite["code"]})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["already_member"])
        self.assertEqual(self.memberships(), [1, child["id"]])

    def test_invalid_hierarchies_do_not_partially_join(self):
        child = self.child("Child")
        invite = self.invite(child["id"])
        with Session(self.engine) as session:
            session.get(Group, 1).parent_id = child["id"]
            session.commit()
        for action in ("preview", "join"):
            self.assertEqual(self.client.post("/group-invitations/" + action, headers=self.new_member, json={"code": invite["code"]}).status_code, 409)
        self.assertEqual(self.memberships(), [])
        with Session(self.engine) as session:
            root = session.get(Group, 1)
            root.parent_id = None
            root.deleted_at = datetime.now(timezone.utc)
            session.commit()
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.new_member, json={"code": invite["code"]}).status_code, 409)
        self.assertEqual(self.memberships(), [])

    def test_revoked_invitation_does_not_add_parent_memberships(self):
        child = self.child("Child")
        invite = self.invite(child["id"])
        self.assertEqual(self.client.delete(f"/groups/{child['id']}/invitations/{invite['id']}", headers=self.teacher).status_code, 204)
        self.assertEqual(self.client.post("/group-invitations/join", headers=self.new_member, json={"code": invite["code"]}).status_code, 410)
        self.assertEqual(self.memberships(), [])

    def test_child_creation_repairs_creators_missing_ancestors(self):
        child = self.child("Child")
        with Session(self.engine) as session:
            session.execute(delete(GroupMember).where(GroupMember.group_id == 1, GroupMember.user_id == 1))
            session.commit()
        grandchild = self.child("Grandchild", child["id"])
        with Session(self.engine) as session:
            memberships = session.scalars(select(GroupMember.group_id).where(GroupMember.user_id == 1).order_by(GroupMember.group_id)).all()
            self.assertEqual(memberships, [1, child["id"], grandchild["id"]])


if __name__ == "__main__":
    unittest.main()
