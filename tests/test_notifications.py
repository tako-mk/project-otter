import unittest

from sqlalchemy import text

import test_groups


class NotificationAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def post(self, content="Hello"):
        response = self.client.post("/channels/2/posts", headers=self.student, json={"content": content})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def summary(self, headers=None):
        response = self.client.get("/notifications/summary", headers=headers or self.teacher)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def inbox(self, headers=None, query=""):
        response = self.client.get("/notifications" + query, headers=headers or self.teacher)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def sql(self, sql):
        with self.engine.begin() as connection:
            connection.execute(text(sql))

    def test_no_backfill_and_fanout_only_to_current_members_excluding_author(self):
        self.assertEqual(self.summary()["unread_count"], 0)
        self.post()
        self.assertEqual(self.summary()["unread_count"], 1)
        self.assertEqual(self.summary(self.student)["unread_count"], 0)
        self.assertEqual(self.summary(self.other_student)["unread_count"], 1)
        with self.engine.connect() as connection:
            recipients = connection.execute(text("SELECT user_id FROM public.notifications ORDER BY user_id")).scalars().all()
        self.assertEqual(recipients, [1, 3])

    def test_inbox_metadata_pagination_and_read_filter(self):
        self.post("First")
        self.post("Second")
        first = self.inbox(query="?limit=1")
        item = first["items"][0]
        self.assertEqual(item["title"], "Second")
        self.assertEqual(item["actor_username"], "user2")
        self.assertEqual(item["group_name"], "Group")
        self.assertEqual(item["kind"], "post_created")
        self.assertNotIn("email", item)
        second = self.inbox(query=f"?limit=1&before_id={first['next_before_id']}")
        self.assertEqual(second["items"][0]["title"], "First")
        self.assertIsNone(second["next_before_id"])
        response = self.client.patch(f"/notifications/{item['id']}/read", headers=self.teacher)
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(len(self.inbox(query="?unread_only=true")["items"]), 1)
        self.assertIsNotNone(self.inbox()["items"][0]["read_at"])
        self.assertEqual(self.summary(self.other_student)["unread_count"], 2)

    def test_channel_read_snapshot_keeps_new_arrivals_unread(self):
        self.post("Before")
        snapshot = self.client.get("/channels/2/read-state", headers=self.teacher).json()
        self.post("After")
        response = self.client.post("/channels/2/read", headers=self.teacher, json={"through_id": snapshot["latest_id"]})
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.summary()["unread_count"], 1)
        self.assertEqual(self.inbox(query="?unread_only=true")["items"][0]["title"], "After")
        self.assertEqual(self.summary(self.other_student)["unread_count"], 2)

    def test_read_all_snapshot_and_channel_isolation(self):
        self.post()
        response = self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "New assignment"})
        self.assertEqual(response.status_code, 201, response.text)
        snapshot = self.summary(self.other_student)
        self.post("Next")
        response = self.client.post("/notifications/read", headers=self.other_student, json={"through_id": snapshot["latest_id"]})
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.summary(self.other_student)["unread_count"], 1)
        self.assertEqual(self.summary()["unread_count"], 2)
        snapshot = self.client.get("/channels/1/read-state", headers=self.student).json()
        self.client.post("/channels/1/read", headers=self.other_student, json={"through_id": 9223372036854775807})
        self.assertEqual(self.summary(self.other_student)["unread_count"], 1)
        self.assertGreater(snapshot["latest_id"], 0)

    def test_assignment_creation_and_real_deadline_changes_only(self):
        response = self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "Report", "deadline": "2026-12-10T17:00:00"})
        self.assertEqual(response.status_code, 201, response.text)
        assignment_id = response.json()["id"]
        for payload in ({"title": "Renamed"}, {"description": "Instructions"}, {"deadline": "2026-12-10T17:00:00"}):
            response = self.client.patch(f"/assignments/{assignment_id}", headers=self.teacher, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.summary(self.student)["unread_count"], 1)
        self.client.patch(f"/assignments/{assignment_id}", headers=self.teacher, json={"deadline": None})
        self.assertEqual([item["kind"] for item in self.inbox(self.student)["items"]], ["deadline_changed", "assignment_created"])
        self.assertEqual(self.inbox(self.student)["items"][0]["title"], "Renamed")
        self.assertEqual(self.summary()["unread_count"], 0)

    def test_post_edit_does_not_generate_event_and_delete_hides_notifications(self):
        post = self.post()
        response = self.client.patch(f"/posts/{post['id']}", headers=self.student, json={"content": "Edited"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.summary()["unread_count"], 1)
        self.assertEqual(self.inbox()["items"][0]["title"], "Edited")
        notification_id = self.inbox()["items"][0]["id"]
        self.client.delete(f"/posts/{post['id']}", headers=self.student)
        self.assertEqual(self.summary()["unread_count"], 0)
        self.assertEqual(self.inbox()["items"], [])
        self.assertEqual(self.client.patch(f"/notifications/{notification_id}/read", headers=self.teacher).status_code, 404)

    def test_deleted_ancestors_and_revoked_memberships_hide_counts(self):
        for mutation, restore in (
            ("UPDATE public.channels SET deleted_at = CURRENT_TIMESTAMP WHERE id = 2", "UPDATE public.channels SET deleted_at = NULL WHERE id = 2"),
            ("UPDATE public.subjects SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.subjects SET deleted_at = NULL WHERE id = 1"),
            ("UPDATE public.groups SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1", "UPDATE public.groups SET deleted_at = NULL WHERE id = 1"),
            ("DELETE FROM public.group_members WHERE user_id = 1", "INSERT INTO public.group_members (user_id, group_id) VALUES (1, 1)"),
            ("DELETE FROM public.subject_members WHERE user_id = 1", "INSERT INTO public.subject_members (user_id, subject_id) VALUES (1, 1)"),
        ):
            self.post()
            self.sql(mutation)
            self.assertEqual(self.summary()["unread_count"], 0)
            self.assertEqual(self.inbox()["items"], [])
            self.sql(restore)
            self.client.post("/notifications/read", headers=self.teacher, json={"through_id": 9223372036854775807})

    def test_deleted_assignment_is_hidden_and_new_members_have_no_backfill(self):
        response = self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "Report"})
        assignment_id = response.json()["id"]
        self.sql("INSERT INTO public.group_members (group_id, user_id) VALUES (1, 6)")
        self.assertEqual(self.summary(self.new_student)["unread_count"], 0)
        self.assertEqual(self.summary(self.student)["unread_count"], 1)
        response = self.client.request("DELETE", f"/assignments/{assignment_id}", headers=self.teacher, json={"confirm_title": "Report"})
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(self.summary(self.student)["unread_count"], 0)

    def test_ownership_authentication_and_validation(self):
        self.post()
        notification_id = self.inbox()["items"][0]["id"]
        self.assertEqual(self.client.patch(f"/notifications/{notification_id}/read", headers=self.other_student).status_code, 404)
        self.assertEqual(self.client.get("/notifications").status_code, 401)
        self.assertEqual(self.client.get("/notifications/summary").status_code, 401)
        self.assertEqual(self.inbox(self.outsider)["items"], [])
        self.assertEqual(self.client.get("/channels/2/read-state", headers=self.outsider).status_code, 403)
        self.assertEqual(self.client.post("/channels/2/read", headers=self.outsider, json={"through_id": 1}).status_code, 403)
        for payload in ({"through_id": -1}, {"through_id": 9223372036854775808}, {"through_id": 1, "user_id": 3}, {}):
            self.assertEqual(self.client.post("/notifications/read", headers=self.teacher, json=payload).status_code, 422)
        self.assertEqual(self.client.get("/notifications?limit=101", headers=self.teacher).status_code, 422)
        self.assertEqual(self.client.get("/notifications?before_id=0", headers=self.teacher).status_code, 422)


if __name__ == "__main__":
    unittest.main()
