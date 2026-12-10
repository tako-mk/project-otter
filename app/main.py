from pathlib import Path
from contextlib import asynccontextmanager
from app.services.learning_worker import start_worker,stop_worker
import hashlib
import re

from fastapi.middleware.cors import CORSMiddleware
from app.services.deployment import cors_origins, validate_production
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from app.routers.account import router as account_router
from app.routers.assignments import router as assignments_router
from app.routers.files import router as files_router
from app.routers.auth import router as auth_router
from app.routers.workspace import router as workspace_router
from app.routers.groups import router as groups_router
from app.routers.group_settings import router as group_settings_router
from app.routers.subjects import router as subjects_router
from app.routers.channels import router as channels_router
from app.routers.notifications import router as notifications_router
from app.routers.feedback import router as feedback_router
from app.routers.my_assignments import router as my_assignments_router
from app.routers.search import router as search_router
from app.routers.learning_feedback import router as learning_feedback_router
from app.routers.learning_progress import router as learning_progress_router

@asynccontextmanager
async def lifespan(app):
    validate_production()
    worker=start_worker()
    try:yield
    finally:stop_worker(worker)


app = FastAPI(title="supportter API",lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=cors_origins(), allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])

app.include_router(auth_router)
app.include_router(account_router)
app.include_router(workspace_router)
app.include_router(groups_router)
app.include_router(group_settings_router)
app.include_router(subjects_router)
app.include_router(channels_router)
app.include_router(notifications_router)
app.include_router(feedback_router)
app.include_router(my_assignments_router)
app.include_router(search_router)
app.include_router(learning_feedback_router)
app.include_router(learning_progress_router)
app.include_router(assignments_router)
app.include_router(files_router)

@app.get("/")
def root():
    return {"message": "project otter api"}


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/ui/assets", StaticFiles(directory=FRONTEND_DIR), name="frontend-assets")


@app.get("/ui/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse(FRONTEND_DIR / "manifest.webmanifest", media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/ui/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(FRONTEND_DIR / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/ui"})


@app.get("/ui/", include_in_schema=False)
@app.get("/ui", include_in_schema=False)
def frontend():
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    for asset in ("app.js", "styles.css", "panels.js", "notifications.js", "feedback.js", "my-assignments.js", "post-files.js", "images.js", "search.js", "live-posts.js", "learning-feedback.js", "learning-progress.js", "mobile.js", "pwa.js", "site-config.js", "channel-members.js", "channel-member-settings.js"):
        version = hashlib.sha256((FRONTEND_DIR / asset).read_bytes()).hexdigest()[:12]
        html = re.sub(
            r"/ui/assets/" + re.escape(asset) + r'(?:\?v=[^"\s]*)?',
            f"/ui/assets/{asset}?v={version}", html,
        )
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
