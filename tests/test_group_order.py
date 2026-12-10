import unittest

from sqlalchemy.orm import Session

import test_groups
from app.models import Group, GroupMember


class GroupOrderAPITests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)

    def tearDown(self):
        test_groups.GroupAPITests.tearDown(self)

    def create_group(self, name, parent_id=None):
        response = self.client.post("/groups", headers=self.teacher, json={"name": name, "parent_id": parent_id})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def order(self, ids, parent_id=None, headers=None):
        return self.client.put("/groups/order", headers=headers or self.teacher, json={"parent_id": parent_id, "group_ids": ids})

    def test_order_is_persisted_and_shared_with_members(self):
        second = self.create_group("Second")
        third = self.create_group("Third")
        with Session(self.engine) as session:
            session.add_all([GroupMember(group_id=second["id"], user_id=2), GroupMember(group_id=third["id"], user_id=2)])
            session.commit()
        ids = [third["id"], 1, second["id"]]
        response = self.order(ids)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([group["id"] for group in response.json()], ids)
        self.assertEqual([group["sort_order"] for group in response.json()], [0, 1, 2])
        for headers in (self.teacher, self.student):
            self.assertEqual([group["id"] for group in self.client.get("/groups", headers=headers).json()], ids)
        with Session(self.engine) as session:
            self.assertEqual(session.get(Group, second["id"]).sort_order, 2)
        newest = self.create_group("Newest")
        self.assertGreater(newest["sort_order"], 2)
        self.assertEqual(self.client.get("/groups", headers=self.teacher).json()[-1]["id"], newest["id"])

    def test_children_reorder_without_changing_parent_or_other_branches(self):
        a = self.create_group("Child A", 1)
        b = self.create_group("Child B", 1)
        other_root = self.create_group("Other root")
        other_child = self.create_group("Other child", other_root["id"])
        response = self.order([b["id"], a["id"]], parent_id=1)
        self.assertEqual(response.status_code, 200, response.text)
        groups = self.client.get("/groups", headers=self.teacher).json()
        self.assertEqual([group["id"] for group in groups if group["parent_id"] == 1], [b["id"], a["id"]])
        with Session(self.engine) as session:
            self.assertEqual(session.get(Group, a["id"]).parent_id, 1)
            self.assertEqual(session.get(Group, b["id"]).parent_id, 1)
            self.assertEqual(session.get(Group, other_child["id"]).sort_order, other_child["sort_order"])
            self.assertEqual(session.get(Group, other_root["id"]).sort_order, other_root["sort_order"])

    def test_students_and_nonmembers_cannot_change_order(self):
        self.assertEqual(self.order([1], headers=self.student).status_code, 403)
        self.assertEqual(self.order([1], headers=self.outsider).status_code, 403)
        self.assertEqual(self.client.put("/groups/order", json={"group_ids": [1]}).status_code, 401)

    def test_hidden_groups_are_not_mutated_or_exposed(self):
        visible = self.create_group("Visible")
        with Session(self.engine) as session:
            hidden = Group(name="Hidden", sort_order=27)
            session.add(hidden)
            session.flush()
            hidden_id = hidden.id
            session.commit()
        response = self.order([visible["id"], 1])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(hidden_id, [group["id"] for group in response.json()])
        self.assertEqual(self.order([visible["id"], hidden_id, 1]).status_code, 403)
        with Session(self.engine) as session:
            self.assertEqual(session.get(Group, hidden_id).sort_order, 27)

    def test_stale_or_partial_payload_does_not_change_order(self):
        second = self.create_group("Second")
        third = self.create_group("Third")
        response = self.order([second["id"], 1])
        self.assertEqual(response.status_code, 409)
        self.assertEqual([group["id"] for group in self.client.get("/groups", headers=self.teacher).json()], [1, second["id"], third["id"]])

    def test_duplicate_unknown_cross_parent_and_extra_fields_are_rejected(self):
        child = self.create_group("Child", 1)
        self.assertEqual(self.order([1, 1]).status_code, 422)
        self.assertEqual(self.order([999]).status_code, 403)
        self.assertEqual(self.order([1, child["id"]]).status_code, 403)
        self.assertEqual(self.order([child["id"]], parent_id=999).status_code, 403)
        self.assertEqual(self.client.put("/groups/order", headers=self.teacher, json={"group_ids": [1], "user_id": 4}).status_code, 422)
        self.assertEqual(self.order([]).status_code, 422)

    def test_deleted_groups_and_removed_membership_cannot_be_reordered(self):
        second = self.create_group("Second")
        self.assertEqual(self.client.request("DELETE", f"/groups/{second['id']}", headers=self.teacher, json={"confirm_name": "Second"}).status_code, 204)
        self.assertEqual(self.order([second["id"], 1]).status_code, 403)
        self.assertEqual(self.order([1]).status_code, 200)
        with Session(self.engine) as session:
            membership = session.query(GroupMember).filter_by(group_id=1, user_id=1).first()
            session.delete(membership)
            session.commit()
        self.assertEqual(self.order([1]).status_code, 403)


if __name__ == "__main__":
    unittest.main()
