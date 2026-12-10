from datetime import datetime, timedelta, timezone
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import get_db
from app.main import app
from app.models import Assignment, Submission
from app.security import create_access_token
from app.services.assignments import submission_response


class AssignmentAPITests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        # SQLite's ID and timestamp defaults emulate the existing PostgreSQL schema.
        columns = {
            "users": "username TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, user_type TEXT NOT NULL, auth_version INTEGER NOT NULL DEFAULT 0, pending_email TEXT, email_change_token_hash TEXT UNIQUE, email_change_expires_at DATETIME",
            "groups": "name TEXT NOT NULL, parent_id INTEGER, deleted_at DATETIME, sort_order INTEGER NOT NULL DEFAULT 0",
            "subjects": "group_id INTEGER, name TEXT, deleted_at DATETIME",
            "group_members": "group_id INTEGER, user_id INTEGER",
            "subject_members": "subject_id INTEGER, user_id INTEGER",
            "channels": "posts_version INTEGER NOT NULL DEFAULT 0, subject_id INTEGER, name TEXT, channel_type TEXT, deleted_at DATETIME",
            "notifications": "user_id INTEGER NOT NULL, actor_id INTEGER, channel_id INTEGER NOT NULL, post_id INTEGER, assignment_id INTEGER, submission_id INTEGER, kind TEXT NOT NULL, read_at DATETIME",
            "posts": "change_version INTEGER NOT NULL DEFAULT 0, channel_id INTEGER, user_id INTEGER, content TEXT, is_update BOOLEAN, deleted_at DATETIME",
            "assignments": "channel_id INTEGER, title TEXT, description TEXT, max_points INTEGER, deadline DATETIME, deleted_at DATETIME",
            "submissions": "assignment_id INTEGER, student_id INTEGER, content TEXT",
            "submission_feedback": "submission_id INTEGER UNIQUE NOT NULL, draft_score INTEGER, draft_max_points INTEGER, published_score INTEGER, published_max_points INTEGER, draft_comment TEXT, published_comment TEXT, returned_by INTEGER, returned_at DATETIME, updated_by INTEGER, updated_at DATETIME, version INTEGER NOT NULL DEFAULT 0",
            "files": "filename TEXT, path TEXT, uploaded_by INTEGER, is_public BOOLEAN, post_id INTEGER, submission_id INTEGER CHECK (post_id IS NULL OR submission_id IS NULL)",
        }
        timestamp = "created_at DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'))"
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
            for table, fields in columns.items():
                connection.exec_driver_sql(
                    f"CREATE TABLE public.{table} (id INTEGER PRIMARY KEY, {fields}, {timestamp})"
                )
            connection.exec_driver_sql("CREATE TABLE public.channel_members (channel_id INTEGER NOT NULL, user_id INTEGER NOT NULL, created_at DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')), PRIMARY KEY (channel_id, user_id))")
            for user_id, role in ((1, "teacher"), (2, "student"), (3, "student"), (4, "teacher"), (5, "student"), (6, "student")):
                connection.exec_driver_sql(
                    "INSERT INTO public.users (id, username, email, password_hash, user_type) VALUES (?, ?, ?, ?, ?)",
                    (user_id, f"user{user_id}", f"user{user_id}@example.invalid", "unused", role),
                )
            for sql in (
                "INSERT INTO public.groups (id, name) VALUES (1, 'Group')",
                "INSERT INTO public.subjects (id, group_id, name) VALUES (1, 1, 'Subject'), (2, 1, 'Other subject')",
                "INSERT INTO public.group_members (group_id, user_id) VALUES (1, 1), (1, 2), (1, 3), (1, 5)",
                "INSERT INTO public.subject_members (subject_id, user_id) VALUES (1, 1), (1, 2), (1, 3), (1, 6)",
                "INSERT INTO public.channels (id, subject_id, channel_type) VALUES (1, 1, 'assignment'), (2, 1, 'chat'), (3, 2, 'assignment'), (4, NULL, 'assignment')",
                "INSERT INTO public.assignments (id, channel_id, title, deadline) VALUES (1, 1, 'Past deadline', '2000-01-01 12:00:00'), (2, 1, 'No deadline', NULL), (3, 1, NULL, NULL), (4, NULL, NULL, NULL), (5, 3, 'Hidden', NULL), (6, 4, 'Orphan channel', NULL)",
                "INSERT INTO public.submissions (id, assignment_id, student_id, content) VALUES (1, 3, 2, NULL)",
            ):
                connection.exec_driver_sql(sql)

        def test_db():
            with Session(self.engine) as session:
                yield session

        from unittest.mock import Mock
        from app.services.storage import SupabaseStorage, get_storage

        self.storage = Mock(spec=SupabaseStorage)
        self.storage.bucket = "attachments"
        self.storage.signed_download_url.return_value = "https://example.supabase.co/signed-download"
        app.dependency_overrides[get_storage] = lambda: self.storage
        app.dependency_overrides[get_db] = test_db
        self.client = TestClient(app)
        self.teacher = {"Authorization": f"Bearer {create_access_token(1)}"}
        self.student = {"Authorization": f"Bearer {create_access_token(2)}"}
        self.other_student = {"Authorization": f"Bearer {create_access_token(3)}"}

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    def test_create_and_read_assignment(self):
        payload = {"title": " Report ", "description": "Instructions", "deadline": "2000-01-01T12:00:00"}
        response = self.client.post("/channels/1/assignments", headers=self.teacher, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        assignment = response.json()
        self.assertEqual(assignment["title"], "Report")
        self.assertEqual(assignment["channel_id"], 1)
        detail = self.client.get(f"/assignments/{assignment['id']}", headers=self.student)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json(), assignment)
        listing = self.client.get("/channels/1/assignments", headers=self.student)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()[0], assignment)
        created = self.client.post("/channels/1/assignments", headers=self.teacher, json={"title": "No deadline"})
        self.assertEqual(created.status_code, 201)
        self.assertIsNone(created.json()["deadline"])

    def test_resubmission_after_deadline_preserves_history(self):
        first = self.client.post("/assignments/1/submissions", headers=self.student, json={"content": "First"})
        second = self.client.post("/assignments/1/submissions", headers=self.student, json={"content": "Revised"})
        for response in (first, second):
            self.assertEqual(response.status_code, 201, response.text)
            self.assertTrue(response.json()["is_late"])
            self.assertEqual(response.json()["student_id"], 2)
            self.assertEqual(response.json()["assignment_id"], 1)
            self.assertNotIn("file_id", response.json())
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        history = self.client.get("/assignments/1/submissions/me", headers=self.student)
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json(), [second.json(), first.json()])

    def test_submission_privacy_and_teacher_listing(self):
        self.client.post("/assignments/2/submissions", headers=self.student, json={"content": "Student 2"})
        other = self.client.post("/assignments/2/submissions", headers=self.other_student, json={"content": "Student 3"})
        self.assertEqual(other.status_code, 201)
        self.assertIsNone(other.json()["is_late"])
        history = self.client.get("/assignments/2/submissions/me", headers=self.other_student)
        self.assertEqual(history.json(), [other.json()])
        listing = self.client.get("/assignments/2/submissions", headers=self.teacher)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual({row["student_id"] for row in listing.json()}, {2, 3})
        forbidden = self.client.get("/assignments/2/submissions", headers=self.student)
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(self.client.get("/assignments/1/submissions/me", headers=self.student).json(), [])

    def test_membership_roles_and_missing_resources(self):
        for user_id in (4, 5, 6):
            headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
            for method, path, payload in (
                ("GET", "/channels/1/assignments", None),
                ("POST", "/channels/1/assignments", {"title": "Forbidden"}),
                ("GET", "/assignments/1", None),
                ("GET", "/assignments/1/submissions/me", None),
                ("GET", "/assignments/1/submissions", None),
                ("POST", "/assignments/1/submissions", {"content": "Forbidden"}),
            ):
                response = self.client.request(method, path, headers=headers, json=payload)
                self.assertEqual(response.status_code, 403, (user_id, path, response.text))
        self.assertEqual(self.client.post("/channels/1/assignments", headers=self.student, json={"title": "Forbidden"}).status_code, 403)
        self.assertEqual(self.client.post("/assignments/1/submissions", headers=self.teacher, json={"content": "Forbidden"}).status_code, 403)
        self.assertEqual(self.client.post("/channels/2/assignments", headers=self.teacher, json={"title": "Wrong type"}).status_code, 409)
        for assignment_id, expected in ((4, 404), (5, 403), (6, 404), (999, 404)):
            self.assertEqual(self.client.get(f"/assignments/{assignment_id}", headers=self.student).status_code, expected)
        self.assertEqual(self.client.get("/channels/999/assignments", headers=self.student).status_code, 404)

    def test_input_validation_and_identity_spoofing(self):
        for payload in (
            {}, {"title": "  "}, {"title": "x", "channel_id": 3},
            {"title": "x", "deadline": "2000-01-01T12:00:00+09:00"},
        ):
            response = self.client.post("/channels/1/assignments", headers=self.teacher, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
        for payload in ({}, {"content": "  "}, {"content": None}, {"content": "x", "student_id": 3}, {"content": "x", "assignment_id": 5}, {"content": "x", "file_id": 1}):
            response = self.client.post("/assignments/1/submissions", headers=self.student, json=payload)
            self.assertEqual(response.status_code, 422, response.text)

    def test_unauthenticated_requests(self):
        for method, path, payload in (
            ("GET", "/channels/1/assignments", None),
            ("POST", "/channels/1/assignments", {"title": "x"}),
            ("GET", "/assignments/1", None),
            ("GET", "/assignments/1/submissions/me", None),
            ("GET", "/assignments/1/submissions", None),
            ("POST", "/assignments/1/submissions", {"content": "x"}),
        ):
            response = self.client.request(method, path, json=payload)
            self.assertEqual(response.status_code, 401)

    def test_legacy_null_fields_and_timestamp_ties(self):
        detail = self.client.get("/assignments/3", headers=self.student)
        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["title"])
        history = self.client.get("/assignments/3/submissions/me", headers=self.student)
        self.assertEqual(history.status_code, 200)
        self.assertIsNone(history.json()[0]["content"])
        with self.engine.begin() as connection:
            for content in ("First", "Second"):
                connection.exec_driver_sql(
                    "INSERT INTO public.submissions (assignment_id, student_id, content, created_at) VALUES (2, 2, ?, '2001-01-01T00:00:00+00:00')",
                    (content,),
                )
        history = self.client.get("/assignments/2/submissions/me", headers=self.student)
        self.assertEqual([row["content"] for row in history.json()], ["Second", "First"])

    def test_multiple_files_per_submission_and_exclusive_target(self):
        from sqlalchemy.exc import IntegrityError

        from app.models import File
        from app.schemas.file import FileResponse

        self.assertNotIn("file_id", Submission.__table__.c)
        with Session(self.engine) as session:
            attachments = [
                File(filename="one.pdf", submission_id=1, created_at=datetime.now(timezone.utc)),
                File(filename="two.pdf", submission_id=1),
                File(filename="pending.pdf"),
                File(filename="post.pdf", post_id=1),
            ]
            session.add_all(attachments)
            session.flush()
            self.assertEqual(
                [row.filename for row in session.query(File).filter_by(submission_id=1).all()],
                ["one.pdf", "two.pdf"],
            )
            self.assertEqual(
                FileResponse.model_validate(attachments[0]).submission_id, 1,
            )
            session.commit()
        with Session(self.engine) as session:
            session.add(File(post_id=1, submission_id=1))
            with self.assertRaises(IntegrityError):
                session.flush()
            session.rollback()

    def upload_test_files(self, headers=None):
        response = self.client.post(
            "/files/upload", headers=headers or self.student,
            files=[
                ("files", ("report.pdf", b"report body", "application/pdf")),
                ("files", ("notes.txt", b"notes body", "text/plain")),
            ],
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_upload_and_attach_multiple_files(self):
        files = self.upload_test_files()
        self.assertEqual(len(files), 2)
        for file in files:
            self.assertEqual(file["uploaded_by"], 2)
            self.assertFalse(file["is_public"])
            self.assertIsNone(file["submission_id"])
            self.assertTrue(file["path"].startswith("attachments/2/"))
        self.assertNotEqual(files[0]["path"], files[1]["path"])
        response = self.client.post(
            "/assignments/1/submissions", headers=self.student,
            json={"file_ids": [file["id"] for file in files]},
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertIsNone(response.json()["content"])
        attached = self.client.get(
            f"/submissions/{response.json()['id']}/files", headers=self.teacher,
        )
        self.assertEqual(attached.status_code, 200)
        self.assertEqual([file["id"] for file in attached.json()], [file["id"] for file in files])
        self.assertTrue(all(file["submission_id"] == response.json()["id"] for file in attached.json()))

    def test_resubmission_reuses_files_without_changing_history(self):
        files = self.upload_test_files()
        payload = {"content": "Report", "file_ids": [file["id"] for file in files]}
        first = self.client.post("/assignments/1/submissions", headers=self.student, json=payload)
        second = self.client.post("/assignments/1/submissions", headers=self.student, json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        first_files = self.client.get(f"/submissions/{first.json()['id']}/files", headers=self.student).json()
        second_files = self.client.get(f"/submissions/{second.json()['id']}/files", headers=self.student).json()
        self.assertEqual([file["id"] for file in first_files], [file["id"] for file in files])
        self.assertTrue(set(file["id"] for file in first_files).isdisjoint(file["id"] for file in second_files))
        self.assertEqual([file["path"] for file in first_files], [file["path"] for file in second_files])
        self.assertTrue(all(file["submission_id"] == first.json()["id"] for file in first_files))

    def test_file_access_respects_submission_and_membership(self):
        files = self.upload_test_files()
        path = f"/files/{files[0]['id']}/download"
        self.assertEqual(self.client.get(path, headers=self.teacher).status_code, 403)
        own = self.client.get(path, headers=self.student)
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.headers["Cache-Control"], "no-store")
        self.assertEqual(own.json()["expires_in"], 60)
        submission = self.client.post(
            "/assignments/1/submissions", headers=self.student,
            json={"file_ids": [file["id"] for file in files]},
        ).json()
        for user_id in (3, 4, 5, 6):
            headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
            self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
            self.assertEqual(self.client.get(f"/submissions/{submission['id']}/files", headers=headers).status_code, 403)
        self.assertEqual(self.client.get(path, headers=self.teacher).status_code, 200)
        self.assertEqual(self.client.get(f"/submissions/{submission['id']}/files", headers=self.student).status_code, 200)
        self.assertEqual(self.client.get("/files/999/download", headers=self.student).status_code, 404)
        self.assertEqual(self.client.get("/submissions/999/files", headers=self.student).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 401)

    def test_attachment_rejection_rolls_back_entire_submission(self):
        from app.models import File

        files = self.upload_test_files()
        with Session(self.engine) as session:
            session.add(File(filename="other", path="attachments/3/other", uploaded_by=3))
            session.commit()
            other_id = session.query(File).filter_by(uploaded_by=3).one().id
        response = self.client.post(
            "/assignments/1/submissions", headers=self.student,
            json={"file_ids": [files[0]["id"], other_id]},
        )
        self.assertEqual(response.status_code, 403)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(File, files[0]["id"]).submission_id)
            self.assertEqual(session.query(Submission).filter_by(assignment_id=1).count(), 0)
        self.assertEqual(
            self.client.post("/assignments/1/submissions", headers=self.student, json={"file_ids": [999]}).status_code,
            404,
        )
        for ids in ([files[0]["id"], files[0]["id"]], [0], list(range(1, 12))):
            self.assertEqual(
                self.client.post("/assignments/1/submissions", headers=self.student, json={"file_ids": ids}).status_code,
                422,
            )
        self.client.post("/assignments/1/submissions", headers=self.student, json={"file_ids": [files[0]["id"]]})
        self.assertEqual(
            self.client.post("/assignments/2/submissions", headers=self.student, json={"file_ids": [files[0]["id"]]}).status_code,
            409,
        )
        with Session(self.engine) as session:
            self.assertEqual(session.query(Submission).filter_by(assignment_id=2).count(), 0)

    def test_upload_validation_and_role(self):
        from app.services.storage import MAX_FILE_BYTES

        response = self.client.post(
            "/files/upload", headers=self.student,
            files={"files": ("large.pdf", b"x" * (MAX_FILE_BYTES + 1))},
        )
        self.assertEqual(response.status_code, 413)
        response = self.client.post(
            "/files/upload", headers=self.student,
            files=[("files", ("small.pdf", b"x"))] * 11,
        )
        self.assertEqual(response.status_code, 422)
        response = self.client.post(
            "/files/upload", headers=self.teacher,
            files={"files": ("report.pdf", b"x")},
        )
        self.assertEqual(response.status_code, 201)
        self.storage.upload.assert_called_once()
        response = self.client.post("/files/upload", files={"files": ("report.pdf", b"x")})
        self.assertEqual(response.status_code, 401)

    def test_partial_upload_failure_rolls_back_and_cleans_objects(self):
        from fastapi import HTTPException
        from app.models import File

        self.storage.upload.side_effect = [None, HTTPException(status_code=502, detail="Storage failure")]
        response = self.client.post(
            "/files/upload", headers=self.student,
            files=[("files", ("one.pdf", b"one")), ("files", ("two.pdf", b"two"))],
        )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.storage.remove.call_count, 2)
        with Session(self.engine) as session:
            self.assertEqual(session.query(File).count(), 0)

    def test_uncertain_upload_commit_preserves_remote_objects(self):
        from unittest.mock import patch
        from sqlalchemy.exc import SQLAlchemyError

        with patch.object(Session, "commit", side_effect=SQLAlchemyError("lost acknowledgement")):
            with self.assertLogs("app.routers.files", level="ERROR"):
                response = self.client.post(
                    "/files/upload", headers=self.student,
                    files={"files": ("one.pdf", b"one")},
                )
        self.assertEqual(response.status_code, 503)
        self.storage.remove.assert_not_called()

    def test_update_own_username(self):
        response = self.client.patch(
            "/auth/me", headers=self.student, json={"username": "  新しい名前  "},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {
            "id": 2, "username": "新しい名前",
            "email": "user2@example.invalid", "user_type": "student",
            "pending_email": None, "email_change_expires_at": None,
        })
        profile = self.client.get("/auth/me", headers=self.student)
        self.assertEqual(profile.json()["username"], "新しい名前")
        with Session(self.engine) as session:
            from app.models import User
            self.assertEqual(session.get(User, 2).username, "新しい名前")
            self.assertEqual(session.get(User, 3).username, "user3")
        teacher = self.client.patch(
            "/auth/me", headers=self.teacher, json={"username": "Teacher"},
        )
        self.assertEqual(teacher.status_code, 200)
        self.assertEqual(teacher.json()["user_type"], "teacher")

    def test_profile_update_cannot_change_role_or_identity(self):
        for payload in (
            {}, {"username": "  "}, {"username": None},
            {"username": "Changed", "user_type": "teacher"},
            {"username": "Changed", "id": 3},
            {"username": "Changed", "email": "other@example.invalid"},
            {"username": "Changed", "password_hash": "value"},
        ):
            response = self.client.patch("/auth/me", headers=self.student, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
        profile = self.client.get("/auth/me", headers=self.student).json()
        self.assertEqual(profile["username"], "user2")
        self.assertEqual(profile["user_type"], "student")
        self.assertEqual(
            self.client.patch("/auth/me", json={"username": "Changed"}).status_code,
            401,
        )

    def test_posts_include_current_author_names(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO public.posts (channel_id, user_id, content) VALUES (2, 1, 'Teacher'), (2, NULL, 'Legacy'), (2, 3, 'Student')"
            )
        response = self.client.get("/channels/2/posts", headers=self.student)
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()
        self.assertEqual([row["username"] for row in rows], ["user1", None, "user3"])
        for row in rows:
            self.assertNotIn("password_hash", row)
            self.assertNotIn("email", row)
        created = self.client.post(
            "/channels/2/posts", headers=self.student, json={"content": "Hello"},
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["username"], "user2")
        renamed = self.client.patch(
            "/auth/me", headers=self.other_student, json={"username": "鈴木さん"},
        )
        self.assertEqual(renamed.status_code, 200)
        rows = self.client.get("/channels/2/posts", headers=self.student).json()
        self.assertEqual(rows[2]["username"], "鈴木さん")
        self.assertEqual(rows[-1], created.json())
        outsider = {"Authorization": "Bearer " + create_access_token(4)}
        self.assertEqual(self.client.get("/channels/2/posts", headers=outsider).status_code, 403)

    def test_submission_author_names_follow_profile_changes(self):
        created = self.client.post(
            "/assignments/1/submissions", headers=self.student, json={"content": "Report"},
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["student_username"], "user2")
        self.client.patch("/auth/me", headers=self.student, json={"username": "提出者の名前"})
        teacher_view = self.client.get("/assignments/1/submissions", headers=self.teacher)
        self.assertEqual(teacher_view.status_code, 200)
        self.assertEqual(teacher_view.json()[0]["student_username"], "提出者の名前")
        own_view = self.client.get("/assignments/1/submissions/me", headers=self.student)
        self.assertEqual(own_view.json()[0]["student_username"], "提出者の名前")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO public.submissions (assignment_id, student_id, content) VALUES (1, NULL, 'Legacy')"
            )
        teacher_view = self.client.get("/assignments/1/submissions", headers=self.teacher)
        self.assertEqual(len(teacher_view.json()), 2)
        self.assertIsNone(teacher_view.json()[0]["student_username"])

    def test_frontend_assets_and_account_role(self):
        page = self.client.get("/ui")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["content-type"])
        self.assertIn("/ui/assets/app.js", page.text)
        for asset in ("app.js", "styles.css"):
            response = self.client.get("/ui/assets/" + asset)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/").json(), {"message": "project otter api"})
        self.assertEqual(self.client.get("/auth/me", headers=self.student).json()["user_type"], "student")
        self.assertEqual(self.client.get("/auth/me", headers=self.teacher).json()["user_type"], "teacher")

    def test_lateness_uses_japan_time_and_exact_deadline(self):
        assignment = Assignment(id=1, deadline=datetime(2026, 11, 16, 12))
        deadline_utc = datetime(2026, 11, 16, 3, tzinfo=timezone.utc)
        for delta, expected in ((-1, False), (0, False), (1, True)):
            submission = Submission(
                id=1, assignment_id=1, student_id=2,
                created_at=deadline_utc + timedelta(microseconds=delta),
            )
            self.assertIs(submission_response(submission, assignment).is_late, expected)
        assignment.deadline = None
        self.assertIsNone(submission_response(submission, assignment).is_late)


if __name__ == "__main__":
    unittest.main()
