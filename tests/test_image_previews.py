import unittest
import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import File
from app.services.files import raster_media_type
from app.services.storage import MAX_FILE_BYTES, SupabaseStorage
import test_groups

PNG = b"\x89PNG\r\n\x1a\n" + b"test raster bytes"


class ImagePreviewAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def file(self):
        response = self.client.post("/files/upload", headers=self.teacher, files={"files": ("image.png", PNG, "image/png")})
        self.assertEqual(response.status_code, 201)
        return response.json()[0]

    def preview(self, file, headers=None):
        return self.client.get(f"/files/{file['id']}/preview", headers=headers or self.teacher)

    def test_preview_checks_actual_bytes_and_sets_private_headers(self):
        file = self.file(); self.storage.read_private.return_value = PNG
        response = self.preview(file)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, PNG)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["content-disposition"], "inline")
        self.assertEqual(self.preview(file, self.student).status_code, 403)
        self.assertEqual(self.client.get(f"/files/{file['id']}/preview").status_code, 401)

    def test_member_preview_detach_delete_and_membership_restrictions(self):
        file = self.file(); self.storage.read_private.return_value = PNG
        post = self.client.post("/channels/2/posts", headers=self.teacher, json={"content": "Image", "file_ids": [file["id"]]}).json()
        self.assertEqual(self.preview(file, self.student).status_code, 200)
        self.assertEqual(self.preview(file, self.outsider).status_code, 403)
        self.client.delete("/groups/1/members/2", headers=self.teacher)
        self.assertEqual(self.preview(file, self.student).status_code, 403)
        self.assertEqual(self.preview(file, self.other_student).status_code, 200)
        self.client.patch(f"/posts/{post['id']}", headers=self.teacher, json={"file_ids": []})
        self.assertEqual(self.preview(file, self.other_student).status_code, 403)
        self.assertEqual(self.preview(file).status_code, 200)
        self.client.patch(f"/posts/{post['id']}", headers=self.teacher, json={"file_ids": [file["id"]]})
        self.client.delete(f"/posts/{post['id']}", headers=self.teacher)
        self.assertEqual(self.preview(file).status_code, 404)

    def test_svg_html_and_fake_png_are_not_embedded(self):
        file = self.file()
        for content in (b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', b'<html>not a png</html>', b'%PDF-1.4', b''):
            self.storage.read_private.return_value = content
            self.assertEqual(self.preview(file).status_code, 415)
        for content, mime in ((PNG, 'image/png'), (b'\xff\xd8\xffabc', 'image/jpeg'), (b'GIF89aabc', 'image/gif'), (b'RIFF1234WEBPabc', 'image/webp')):
            self.assertEqual(raster_media_type(content), mime)

    def test_submission_images_keep_existing_student_privacy(self):
        file = self.client.post('/files/upload',headers=self.student,files={'files':('student.png',PNG)}).json()[0]
        self.storage.read_private.return_value = PNG
        submission = self.client.post('/assignments/3/submissions',headers=self.student,json={'file_ids':[file['id']]})
        self.assertEqual(submission.status_code, 201)
        self.assertEqual(self.preview(file).status_code, 200)
        self.assertEqual(self.preview(file,self.student).status_code, 200)
        self.assertEqual(self.preview(file,self.other_student).status_code, 403)

    def test_denial_does_not_read_storage_and_storage_failure_is_reported(self):
        file = self.file()
        self.assertEqual(self.preview(file,self.outsider).status_code, 403)
        self.storage.read_private.assert_not_called()
        self.storage.read_private.side_effect = HTTPException(502,'Image unavailable')
        self.assertEqual(self.preview(file).status_code, 502)
        self.assertEqual(self.client.get('/files/99999/preview',headers=self.teacher).status_code, 404)


class ImageStorageTests(unittest.TestCase):
    def storage(self, data=PNG, public=False):
        def handler(request):
            if '/bucket/' in request.url.path:
                return httpx.Response(200,json={'public':public})
            return httpx.Response(200,content=data)
        return SupabaseStorage(httpx.Client(base_url='https://example.invalid/storage/v1/', transport=httpx.MockTransport(handler)), 'attachments')

    def test_read_private_uses_authenticated_object_and_limits_size(self):
        storage = self.storage()
        try:
            self.assertEqual(storage.read_private('attachments/1/image'), PNG)
            for path in ('attachments/../image','/bad','attachments//bad'):
                with self.assertRaises(HTTPException) as failure:
                    storage.read_private(path)
                self.assertEqual(failure.exception.status_code, 409)
        finally: storage.client.close()
        for data, public, expected in ((b'x'*(MAX_FILE_BYTES+1),False,413),(PNG,True,503)):
            storage = self.storage(data,public)
            try:
                with self.assertRaises(HTTPException) as failure:
                    storage.read_private('attachments/1/image')
                self.assertEqual(failure.exception.status_code, expected)
            finally: storage.client.close()


if __name__ == '__main__':
    unittest.main()
