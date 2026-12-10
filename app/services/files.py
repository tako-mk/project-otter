from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import File, Post, Submission, User
from app.services.membership import get_member_channel
from app.services.assignments import get_member_assignment


def get_viewable_submission(db: Session, user: User, submission_id: int) -> Submission:
    submission = db.get(Submission, submission_id)
    if submission is None or submission.assignment_id is None:
        raise HTTPException(status_code=404, detail="提出が見つかりません")
    get_member_assignment(db, user.id, submission.assignment_id)
    if user.user_type != "teacher" and submission.student_id != user.id:
        raise HTTPException(status_code=403, detail="この提出を閲覧できません")
    return submission


def attach_submission_files(
    db: Session, user: User, submission: Submission, file_ids: list[int],
):
    if not file_ids:
        return
    # Lock in ID order so concurrent submissions cannot claim the same draft.
    files = db.scalars(
        select(File).where(File.id.in_(file_ids)).order_by(File.id).with_for_update()
    ).all()
    if len(files) != len(file_ids):
        raise HTTPException(status_code=404, detail="添付ファイルが見つかりません")

    for file in files:
        if file.uploaded_by != user.id:
            raise HTTPException(status_code=403, detail="本人がアップロードしたファイルのみ添付できます")
        if file.post_id is not None or not file.path:
            raise HTTPException(status_code=409, detail="このファイルは提出に添付できません")
        if file.submission_id is None:
            file.submission_id = submission.id
            continue

        previous = db.get(Submission, file.submission_id)
        if (
            previous is None
            or previous.student_id != user.id
            or previous.assignment_id != submission.assignment_id
        ):
            raise HTTPException(status_code=409, detail="別の課題の提出ファイルは再利用できません")

        # Resubmission shares the stored object and preserves the prior metadata.
        db.add(File(
            filename=file.filename,
            path=file.path,
            uploaded_by=file.uploaded_by,
            is_public=False,
            submission_id=submission.id,
        ))


def get_viewable_post(db: Session, user: User, post_id: int) -> Post:
    post = db.get(Post, post_id)
    if post is None or post.deleted_at is not None or post.channel_id is None:
        raise HTTPException(404, "投稿が見つかりません")
    get_member_channel(db, user.id, post.channel_id)
    return post


def replace_post_files(db: Session, user: User, post: Post, file_ids: list[int]):
    # Lock all involved files in a stable order, after the group and post locks.
    rows = db.scalars(select(File).where(or_(File.post_id == post.id, File.id.in_(file_ids)))
                      .order_by(File.id).with_for_update().execution_options(populate_existing=True)).all()
    by_id = {file.id: file for file in rows}
    for file_id in file_ids:
        file = by_id.get(file_id)
        if file is None:
            raise HTTPException(404, "添付ファイルが見つかりません")
        if not file.path or file.submission_id is not None or file.post_id not in (None, post.id):
            raise HTTPException(409, "このファイルは投稿に添付できません")
        if file.post_id is None and file.uploaded_by != user.id:
            raise HTTPException(403, "本人がアップロードしたファイルのみ添付できます")
    selected = set(file_ids)
    for file in rows:
        if file.post_id == post.id and file.id not in selected:
            file.post_id = None
            file.is_public = False
        elif file.id in selected:
            file.post_id = post.id
            file.is_public = False


def get_viewable_file(db: Session, user: User, file_id: int) -> File:
    file = db.get(File, file_id)
    if file is None or not file.path:
        raise HTTPException(404, "ファイルが見つかりません")
    if file.submission_id is not None:
        get_viewable_submission(db, user, file.submission_id)
    elif file.post_id is not None:
        get_viewable_post(db, user, file.post_id)
    elif file.uploaded_by != user.id:
        raise HTTPException(403, "このファイルを閲覧できません")
    return file


def raster_media_type(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(415, "このファイルは画像プレビューに対応していません")
