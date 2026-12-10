import os
from collections.abc import Iterator
from urllib.parse import quote

from fastapi import HTTPException
import httpx

MAX_FILES = 10
MAX_FILE_BYTES = 6 * 1024 * 1024
DOWNLOAD_TTL_SECONDS = 60


class SupabaseStorage:
    def __init__(self, client: httpx.Client, bucket: str):
        self.client = client
        self.bucket = bucket

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self.client.request(method, path, **kwargs)
            response.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(
                status_code=502, detail="Storageへのアクセスに失敗しました。設定と通信を確認してください。",
            ) from None
        return response

    def ensure_private_bucket(self, bucket: str):
        response = self._request("GET", f"bucket/{quote(bucket, safe='')}")
        try:
            private = response.json()["public"] is False
        except (ValueError, KeyError, TypeError):
            raise HTTPException(status_code=502, detail="Storageから不正な応答が返されました") from None
        if not private:
            raise HTTPException(status_code=503, detail="提出ファイルには非公開バケットが必要です")

    def upload(self, path: str, content: bytes):
        self._request(
            "POST", f"object/{quote(path, safe='/')}",
            content=content,
            headers={"Content-Type": "application/octet-stream", "x-upsert": "false"},
        )

    def read_private(self, path: str) -> bytes:
        if any(part in ("", ".", "..") for part in path.split("/")):
            raise HTTPException(409, "ファイルの保存先が不正です")
        self.ensure_private_bucket(path.partition("/")[0])
        try:
            with self.client.stream("GET", f"object/{quote(path, safe='/')}") as response:
                response.raise_for_status()
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=64 * 1024):
                    content.extend(chunk)
                    if len(content) > MAX_FILE_BYTES:
                        raise HTTPException(413, "プレビューできる画像は6MiBまでです")
                return bytes(content)
        except httpx.HTTPError:
            raise HTTPException(502, "画像の取得に失敗しました。更新してお試しください。") from None

    def remove(self, path: str):
        bucket, _, object_name = path.partition("/")
        self._request(
            "DELETE", f"object/{quote(bucket, safe='')}",
            json={"prefixes": [object_name]},
        )

    def signed_download_url(self, path: str, filename: str) -> str:
        if any(part in ("", ".", "..") for part in path.split("/")):
            raise HTTPException(status_code=409, detail="ファイルの保存先が不正です")
        bucket, _, _ = path.partition("/")
        self.ensure_private_bucket(bucket)
        response = self._request(
            "POST", f"object/sign/{quote(path, safe='/')}",
            json={"expiresIn": DOWNLOAD_TTL_SECONDS},
        )
        try:
            signed_path = response.json()["signedURL"]
            if not isinstance(signed_path, str) or not signed_path.startswith("/object/sign/"):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise HTTPException(status_code=502, detail="Storageから不正な応答が返されました") from None
        return (
            str(self.client.base_url).rstrip("/") + signed_path
            + "&download=" + quote(filename, safe="")
        )


def get_storage() -> Iterator[SupabaseStorage]:
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_SECRET_KEY", "") or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "attachments")
    if not url or not key or not bucket:
        raise HTTPException(
            status_code=503,
            detail="SUPABASE_URL、サーバー用のSupabase APIキー、保存先バケットを設定してください",
        )
    headers = {"apikey": key}
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    with httpx.Client(
        base_url=f"{url}/storage/v1/",
        headers=headers,
        timeout=30,
    ) as client:
        yield SupabaseStorage(client, bucket)
