import json
import logging
import threading
import time
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from sqlalchemy import select,update
from app.database import SessionLocal
from app.models import AIAnalysis,User
from app.services.assignments import JAPAN_TIME
from app.services.learning_config import LearningConfig
from app.services.learning_context import build_learning_context,scope_is_current
from app.services.learning_documents import extract_learning_text
from app.services.learning_jobs import enqueue,utc
from app.services.ollama_learning import LearningGenerationError,OllamaLearningService
from app.schemas.learning_feedback import GeneratedLearningFeedback
from app.services.storage import get_storage

logger=logging.getLogger(__name__)


def schedule_weekly(factory,config,now=None):
    if not config.weekly_enabled:return 0
    now=now or datetime.now(timezone.utc);local=now.astimezone(JAPAN_TIME)
    monday=local.date()-timedelta(days=local.weekday())
    due=datetime.combine(monday,datetime.min.time(),tzinfo=JAPAN_TIME)+timedelta(days=config.weekly_day,hours=config.weekly_hour)
    if local<due:return 0
    with factory() as db:ids=list(db.scalars(select(User.id).where(User.user_type=='student')))
    added=0
    for user_id in ids:
        with factory() as db:
            week_begin=datetime.combine(monday,datetime.min.time(),tzinfo=JAPAN_TIME)
            done=db.scalar(select(AIAnalysis.id).where(AIAnalysis.user_id==user_id,AIAnalysis.status=='completed',AIAnalysis.completed_at>=week_begin).limit(1))
            if done:continue
            previous=db.scalar(select(AIAnalysis.id).where(AIAnalysis.user_id==user_id,AIAnalysis.week_start==monday))
            if previous:continue
            job=enqueue(db,user_id,config,'weekly',now,monday)
            added+=int(job.trigger=='weekly' and job.week_start==monday);db.commit()
    return added


def recover_stale(factory,config,now=None):
    now=now or datetime.now(timezone.utc)
    with factory() as db:
        db.execute(update(AIAnalysis).where(AIAnalysis.status=='running',AIAnalysis.started_at<now-timedelta(seconds=max(1800,config.timeout*3)))
            .values(status='failed',completed_at=now,run_token=None,error_message='処理が中断されました。もう一度作成してください。'))
        db.commit()


def run_one(factory=SessionLocal,config=None,service_factory=OllamaLearningService,storage_factory=get_storage,target_job_id=None):
    config=config or LearningConfig.load()
    if not config.configured:return False
    token=str(uuid4())
    with factory() as db:
        query=select(AIAnalysis).where(AIAnalysis.status=='queued')
        if target_job_id is not None:query=query.where(AIAnalysis.id==target_job_id)
        job=db.scalar(query.order_by(AIAnalysis.id).with_for_update(skip_locked=True).limit(1))
        if job is None:return False
        job.status='running';job.started_at=datetime.now(timezone.utc);job.run_token=token;job.model_name=config.model
        job_id,user_id,start,end=job.id,job.user_id,utc(job.period_start),utc(job.period_end);db.commit()
    try:
        with factory() as db:
            user=db.get(User,user_id)
            if user is None or user.user_type!='student':raise LearningGenerationError('対象アカウントを利用できません。')
            context,scope,attachments=build_learning_context(db,user,config,start,end)
        notes=context['coverage']['attachment_notes'];storage_iterator=None;storage=None
        try:
            for file in attachments:
                filename=file['filename'] or ''
                if not filename.lower().endswith(('.pdf','.docx','.txt','.md','.csv','.py','.js','.html','.css','.sql','.json')):
                    notes.append({'filename':filename,'status':'この形式の本文抽出には未対応'});continue
                try:
                    if storage is None:storage_iterator=storage_factory();storage=next(storage_iterator)
                    text,note=extract_learning_text(filename,storage.read_private(file['path']))
                    if text:
                        target=next(item for item in context['evidence'] if item['id']==file['evidence_id'])
                        target.setdefault('attachment_excerpts',[]).append({'filename':filename,'text':text})
                        context['coverage']['attachments_read']+=1
                    notes.append({'filename':filename,'status':note})
                except Exception:notes.append({'filename':filename,'status':'添付本文を取得できませんでした'})
        finally:
            if storage_iterator and hasattr(storage_iterator,'close'):storage_iterator.close()
        # Keep the request bounded while retaining numeric metrics and recent work first.
        while len(json.dumps(context,ensure_ascii=False))>config.context_chars and len(context['evidence'])>1:
            context['evidence'].pop();context['coverage']['context_truncated']=True
        if len(json.dumps(context,ensure_ascii=False))>config.context_chars:
            raise LearningGenerationError('学習記録が大きいため分析できませんでした。対象期間を短くしてください。')
        context['coverage']['assignments_included']=sum(item['id'].startswith('assignment:') for item in context['evidence'])
        context['coverage']['posts_included']=sum(item['id'].startswith('post:') for item in context['evidence'])
        context['coverage']['attachments_included']=sum(len(item.get('attachment_excerpts',[])) for item in context['evidence'])
        if context['evidence']:
            generated=service_factory(config).generate(context)
        else:
            generated=GeneratedLearningFeedback(summary='分析できる学習記録がまだありません。課題への提出など、学習記録が増えたら再作成してください。',next_actions=['取り組める課題を確認し、提出内容や質問を記録してください。'],limitations=['十分な学習記録がないため、得意・苦手の判断は行っていません。'])
        evidence=[{'id':item['id'],'subject_id':item['subject_id'],'subject_name':item['subject_name'],'title':item.get('title') or ('自分の投稿' if item.get('role')=='self' else '教員の投稿')} for item in context['evidence']]
        report={'feedback':generated.model_dump(),'metrics':context['metrics'],'coverage':context['coverage'],'evidence':evidence,'period_start':start.isoformat(),'period_end':end.isoformat()}
        with factory() as db:
            job=db.scalar(select(AIAnalysis).where(AIAnalysis.id==job_id,AIAnalysis.run_token==token,AIAnalysis.status=='running').with_for_update())
            if job is None:return True
            user=db.get(User,user_id)
            if user is None or user.user_type!='student' or not scope_is_current(db,user_id,scope):
                raise LearningGenerationError('分析中に所属や対象データが変更されました。もう一度作成してください。')
            job.result=json.dumps(report,ensure_ascii=False);job.source_scope=scope;job.status='completed';job.completed_at=datetime.now(timezone.utc);job.run_token=None;job.error_message=None;db.commit()
    except Exception as failure:
        message=str(failure) if isinstance(failure,LearningGenerationError) else 'フィードバックの作成に失敗しました。時間をおいて再作成してください。'
        logger.warning('Learning feedback generation failed: %s',type(failure).__name__)
        with factory() as db:
            db.execute(update(AIAnalysis).where(AIAnalysis.id==job_id,AIAnalysis.run_token==token,AIAnalysis.status=='running').values(status='failed',completed_at=datetime.now(timezone.utc),run_token=None,error_message=message[:500]));db.commit()
    return True


def start_worker():
    config=LearningConfig.load()
    if not config.worker_enabled or not config.configured:return None
    stop=threading.Event()
    def loop():
        last_schedule=0
        while not stop.is_set():
            try:
                if time.monotonic()-last_schedule>=60:
                    recover_stale(SessionLocal,config);schedule_weekly(SessionLocal,config);last_schedule=time.monotonic()
                if run_one(SessionLocal,config):continue
            except Exception as failure:logger.warning('Learning worker unavailable: %s',type(failure).__name__)
            stop.wait(5)
    thread=threading.Thread(target=loop,name='supportter-learning-feedback',daemon=True);thread.start()
    return stop,thread


def stop_worker(worker):
    if worker:worker[0].set();worker[1].join(timeout=1)
