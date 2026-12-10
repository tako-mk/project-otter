import logging
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File as FileBody, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import File, User
from app.schemas.file import FileDownloadResponse, FileResponse
from app.services.auth_services import get_current_user
from app.services.files import get_viewable_submission, get_viewable_file, raster_media_type
from app.services.storage import (
    DOWNLOAD_TTL_SECONDS, MAX_FILE_BYTES, MAX_FILES, SupabaseStorage, get_storage,
)

router = APIRouter(tags=["files"])
logger = logging.getLogger(__name__)

DBSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
Storage = Annotated[SupabaseStorage, Depends(get_storage)]


@router.post("/files/upload", response_model=list[FileResponse], status_code=status.HTTP_201_CREATED)
def upload_files(
    files: Annotated[list[UploadFile], FileBody(min_length=1, max_length=MAX_FILES)],
    db: DBSession,
    current_user: CurrentUser,
    storage: Storage,
):
    if current_user.user_type not in ("student", "teacher"):
        raise HTTPException(status_code=403, detail="ファイルのアップロードには生徒または教員権限が必要です")

    uploads = []
    for upload in files:
        filename = (upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
            raise HTTPException(status_code=422, detail="ファイル名が不正です")
        content = upload.file.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="ファイルは1件6MiB以下にしてください")
        uploads.append((filename, content))

    storage.ensure_private_bucket(storage.bucket)
    rows = []
    attempted_paths = []
    try:
        for filename, content in uploads:
            path = f"{storage.bucket}/{current_user.id}/{uuid4().hex}"
            row = File(
                filename=filename, path=path,
                uploaded_by=current_user.id, is_public=False,
            )
            db.add(row)
            rows.append(row)
        db.flush()
        for row, (_, content) in zip(rows, uploads):
            # Include an upload that times out after the remote object was created.
            attempted_paths.append(row.path)
            storage.upload(row.path, content)
        response = [FileResponse.model_validate(row) for row in rows]
    except Exception:
        db.rollback()
        for path in attempted_paths:
            try:
                storage.remove(path)
            except HTTPException:
                logger.error("Failed to clean up uncommitted upload: %s", path)
        raise

    try:
        db.commit()
    except SQLAlchemyError:
        # A lost commit acknowledgement can mean the rows were committed.
        # Retain objects so a committed attachment cannot lose its content.
        logger.error("Upload commit failed; check these storage paths: %s", attempted_paths)
        db.rollback()
        raise HTTPException(status_code=503, detail="ファイル登録の結果を確認できませんでした") from None
    return response


@router.get("/submissions/{submission_id}/files", response_model=list[FileResponse])
def list_submission_files(submission_id: int, db: DBSession, current_user: CurrentUser):
    submission = get_viewable_submission(db, current_user, submission_id)
    files = select(File).where(File.submission_id == submission.id).order_by(File.id)
    return db.scalars(files).all()


@router.get("/files/{file_id}/download", response_model=FileDownloadResponse)
def download_file(
    file_id: int, response: Response, db: DBSession,
    current_user: CurrentUser, storage: Storage,
):
    file = get_viewable_file(db, current_user, file_id)

    response.headers["Cache-Control"] = "no-store"
    return FileDownloadResponse(
        url=storage.signed_download_url(file.path, file.filename or "download"),
        expires_in=DOWNLOAD_TTL_SECONDS,
    )


@router.get("/files/{file_id}/preview", response_class=Response)
def preview_file(file_id: int, db: DBSession, current_user: CurrentUser, storage: Storage):
    file = get_viewable_file(db, current_user, file_id)
    content = storage.read_private(file.path)
    return Response(content=content, media_type=raster_media_type(content), headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline", "Content-Security-Policy": "default-src 'none'; sandbox",
    })
