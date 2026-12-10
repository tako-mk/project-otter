import json
from datetime import datetime,timedelta,timezone
from fastapi import HTTPException
from sqlalchemy import select
from app.models import AIAnalysis,User
from app.services.assignments import JAPAN_TIME
from app.services.learning_context import scope_is_current
from app.schemas.learning_feedback import LearningJobResponse,GeneratedLearningFeedback


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def enqueue(db,user_id,config,trigger='manual',now=None,week_start=None):
    now=now or datetime.now(timezone.utc)
    user=db.scalar(select(User).where(User.id==user_id).with_for_update().execution_options(populate_existing=True))
    if user is None or user.user_type!='student':raise HTTPException(403,'学習フィードバックは生徒アカウントで利用できます')
    if week_start is not None:
        previous=db.scalar(select(AIAnalysis).where(AIAnalysis.user_id==user_id,AIAnalysis.week_start==week_start))
        if previous:return previous
    active=db.scalar(select(AIAnalysis).where(AIAnalysis.user_id==user_id,AIAnalysis.status.in_(['queued','running'])))
    if active:return active
    if trigger=='weekly' and week_start is not None:
        week_begin=datetime.combine(week_start,datetime.min.time(),tzinfo=JAPAN_TIME)
        completed=db.scalar(select(AIAnalysis).where(AIAnalysis.user_id==user_id,AIAnalysis.status=='completed',AIAnalysis.completed_at>=week_begin).order_by(AIAnalysis.id.desc()).limit(1))
        if completed:return completed
    if trigger=='manual':
        previous=db.scalar(select(AIAnalysis).where(AIAnalysis.user_id==user_id,AIAnalysis.status=='completed').order_by(AIAnalysis.id.desc()).limit(1))
        if previous and previous.completed_at and (now-utc(previous.completed_at)).total_seconds()<60:
            raise HTTPException(429,'作成直後です。1分ほど待ってから再作成してください。')
    job=AIAnalysis(user_id=user_id,status='queued',trigger=trigger,period_start=now-timedelta(days=config.lookback_days),period_end=now,week_start=week_start)
    db.add(job);db.flush();return job


def public_job(db,job,user_id):
    report=None;available=True
    if job.status=='completed' and job.result:
        available=scope_is_current(db,user_id,job.source_scope)
        if available:
            try:
                report=json.loads(job.result)
                if not isinstance(report,dict) or not isinstance(report.get('metrics'),list) or not isinstance(report.get('coverage'),dict) or not isinstance(report.get('evidence'),list):raise ValueError
                GeneratedLearningFeedback.model_validate(report['feedback'])
            except (ValueError,TypeError,KeyError):available=False;report=None
    return LearningJobResponse(id=job.id,status=job.status,trigger=job.trigger,created_at=utc(job.created_at),period_start=utc(job.period_start) if job.period_start else None,period_end=utc(job.period_end) if job.period_end else None,
        completed_at=utc(job.completed_at) if job.completed_at else None,error_message=job.error_message,model_name=job.model_name,available=available,report=report)
