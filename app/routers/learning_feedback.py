from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import AIAnalysis,User
from app.schemas.learning_feedback import LearningJobResponse,LearningJobPage
from app.services.auth_services import get_current_user
from app.services.learning_config import LearningConfig
from app.services.learning_jobs import enqueue,public_job

router=APIRouter(tags=['learning feedback'])
DBSession=Annotated[Session,Depends(get_db)]
CurrentUser=Annotated[User,Depends(get_current_user)]


def student(user):
    if user.user_type!='student':raise HTTPException(403,'学習フィードバックは生徒アカウントで利用できます')


@router.get('/me/learning-feedback/config')
def learning_config(current_user:CurrentUser):
    student(current_user);config=LearningConfig.load()
    return {'configured':config.configured,'enabled':config.configured and config.worker_enabled,'lookback_days':config.lookback_days,'weekly_enabled':config.weekly_enabled and config.worker_enabled,'weekly_day':config.weekly_day,'weekly_hour':config.weekly_hour,'comparison_min_students':config.min_peers}


@router.post('/me/learning-feedback',response_model=LearningJobResponse,status_code=202)
def create_learning_feedback(db:DBSession,current_user:CurrentUser):
    student(current_user);config=LearningConfig.load()
    if not config.configured or not config.worker_enabled:raise HTTPException(503,'AIフィードバックの接続・自動生成設定がまだ有効ではありません。')
    job=enqueue(db,current_user.id,config);response=public_job(db,job,current_user.id);db.commit();return response


@router.get('/me/learning-feedback',response_model=LearningJobPage)
def learning_feedback_list(db:DBSession,current_user:CurrentUser,before_id:Annotated[int|None,Query(gt=0,le=9223372036854775807)]=None):
    student(current_user)
    query=select(AIAnalysis).where(AIAnalysis.user_id==current_user.id)
    if before_id is not None:query=query.where(AIAnalysis.id<before_id)
    rows=db.scalars(query.order_by(AIAnalysis.id.desc()).limit(11)).all()
    return LearningJobPage(items=[public_job(db,job,current_user.id) for job in rows[:10]],next_before_id=rows[9].id if len(rows)>10 else None)


@router.get('/me/learning-feedback/{job_id}',response_model=LearningJobResponse)
def learning_feedback_detail(job_id:int,db:DBSession,current_user:CurrentUser):
    student(current_user);job=db.scalar(select(AIAnalysis).where(AIAnalysis.id==job_id,AIAnalysis.user_id==current_user.id))
    if job is None:raise HTTPException(404,'フィードバックが見つかりません')
    return public_job(db,job,current_user.id)
