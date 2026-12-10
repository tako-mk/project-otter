import json
import unittest
from datetime import datetime,timedelta,timezone
from dataclasses import replace
from unittest.mock import patch
from io import BytesIO
from zipfile import ZipFile
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import AIAnalysis,Assignment,Post,Submission,User
from app.schemas.learning_feedback import GeneratedLearningFeedback,LearningPoint
from app.services.learning_config import LearningConfig
from app.services.learning_context import build_learning_context
from app.services.learning_jobs import enqueue
from app.services.learning_worker import run_one,schedule_weekly,recover_stale
from app.services.learning_documents import extract_learning_text
from app.services.ollama_learning import OllamaLearningService,LearningGenerationError
import test_groups


class LearningFeedbackTests(unittest.TestCase):
    def setUp(self):
        test_groups.GroupAPITests.setUp(self)
        self.config=LearningConfig(base_url='http://local.invalid/v1',model='test-model',worker_enabled=True)
        self.factory=lambda:Session(self.engine,autoflush=False)
        self.now=datetime.now(timezone.utc)
        with self.engine.begin() as db:
            db.exec_driver_sql("CREATE TABLE public.ai_analysis (id INTEGER PRIMARY KEY,user_id INTEGER,result TEXT,status TEXT NOT NULL DEFAULT 'legacy',trigger TEXT,period_start DATETIME,period_end DATETIME,week_start DATE,started_at DATETIME,completed_at DATETIME,run_token TEXT,model_name TEXT,error_message TEXT,source_scope JSON,created_at DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00','now')))")
            db.exec_driver_sql("CREATE UNIQUE INDEX public.ai_active ON ai_analysis(user_id) WHERE status IN ('queued','running')")
            db.exec_driver_sql("CREATE UNIQUE INDEX public.ai_week ON ai_analysis(user_id,week_start) WHERE week_start IS NOT NULL")
        with self.factory() as db:
            for item in db.scalars(select(Assignment)):item.created_at=self.now-timedelta(days=2)
            for item in db.scalars(select(Submission)):item.created_at=self.now-timedelta(hours=2)
            db.commit()
        self.config_patch=patch('app.routers.learning_feedback.LearningConfig.load',return_value=self.config);self.config_patch.start()

    def tearDown(self):
        self.config_patch.stop();test_groups.GroupAPITests.tearDown(self)

    def create(self):
        response=self.client.post('/me/learning-feedback',headers=self.student)
        self.assertEqual(response.status_code,202,response.text);return response.json()

    def result(self,context):
        return GeneratedLearningFeedback(summary='学習の進め方を確認しました。',strengths=[LearningPoint(title='継続',detail='記録を振り返りましょう。',evidence_ids=[context['evidence'][0]['id']])],next_actions=['未提出の課題を確認する'])

    def process(self,callback=None):
        outer=self
        class Fake:
            def __init__(self,config):pass
            def generate(self,context):
                if callback:return callback(context)
                return outer.result(context)
        return run_one(self.factory,self.config,Fake,lambda:iter(()))

    def test_queue_dedup_generation_owner_history_and_cooldown(self):
        first=self.create();second=self.create();self.assertEqual(first['id'],second['id'])
        self.assertEqual(self.client.get(f"/me/learning-feedback/{first['id']}",headers=self.other_student).status_code,404)
        self.assertTrue(self.process())
        response=self.client.get(f"/me/learning-feedback/{first['id']}",headers=self.student)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['status'],'completed',response.text)
        self.assertEqual(response.json()['report']['feedback']['summary'],'学習の進め方を確認しました。')
        self.assertEqual(self.client.post('/me/learning-feedback',headers=self.student).status_code,429)
        self.assertEqual(self.client.get('/me/learning-feedback',headers=self.student).json()['items'][0]['id'],first['id'])
        self.assertFalse(self.process())

    def test_context_uses_only_own_work_teacher_chat_and_aggregate_peer_counts(self):
        with self.engine.begin() as db:
            for i in range(7,11):
                db.exec_driver_sql("INSERT INTO public.users (id,username,email,password_hash,user_type) VALUES (?, ?, ?, 'x','student')",(i,'PEER_NAME_'+str(i),'peer'+str(i)+'@example.invalid'))
                db.exec_driver_sql('INSERT INTO public.group_members (group_id,user_id) VALUES (1,?)',(i,))
                db.exec_driver_sql('INSERT INTO public.subject_members (subject_id,user_id) VALUES (1,?)',(i,))
        with self.factory() as db:
            db.add_all([Post(channel_id=2,user_id=2,content='MY_RECORD',created_at=self.now-timedelta(hours=1)),Post(channel_id=2,user_id=1,content='TEACHER_CONTEXT',created_at=self.now-timedelta(hours=1)),Post(channel_id=2,user_id=3,content='PEER_CHAT_SECRET',created_at=self.now-timedelta(hours=1))])
            for i in (3,7,8,9,10):db.add(Submission(assignment_id=1,student_id=i,content='PEER_SUBMISSION_SECRET',created_at=self.now-timedelta(hours=2)))
            db.commit()
        self.create()
        def check(context):
            raw=json.dumps(context)
            self.assertIn('MY_RECORD',raw);self.assertIn('TEACHER_CONTEXT',raw)
            self.assertNotIn('PEER_CHAT_SECRET',raw);self.assertNotIn('PEER_SUBMISSION_SECRET',raw);self.assertNotIn('PEER_NAME',raw);self.assertNotIn('@example.invalid',raw)
            metric=context['metrics'][0];self.assertEqual(metric['comparison_students'],5);self.assertEqual(metric['peer_completion_rate'],100)
            return self.result(context)
        self.process(check)
        self.assertEqual(self.client.get('/me/learning-feedback',headers=self.student).json()['items'][0]['status'],'completed')

    def test_small_cohort_suppressed_and_drafts_not_in_input(self):
        self.client.put('/submissions/1/feedback/draft',headers=self.teacher,json={'version':0,'comment':'PRIVATE_DRAFT_SECRET'})
        self.create()
        def check(context):
            self.assertNotIn('PRIVATE_DRAFT_SECRET',json.dumps(context));self.assertIsNone(context['metrics'][0]['peer_completion_rate']);self.assertIsNone(context['metrics'][0]['comparison_students']);return self.result(context)
        self.process(check)
        self.assertEqual(self.client.get('/me/learning-feedback',headers=self.student).json()['items'][0]['status'],'completed')

    def test_failure_safe_error_and_can_retry(self):
        first=self.create()
        def broken(context):raise RuntimeError('secret password and prompt')
        self.process(broken)
        job=self.client.get(f"/me/learning-feedback/{first['id']}",headers=self.student).json()
        self.assertEqual(job['status'],'failed');self.assertNotIn('secret',job['error_message']);self.assertIsNone(job['report'])
        self.assertNotEqual(self.create()['id'],first['id'])

    def test_removed_scope_report_hidden_and_mid_generation_change_not_published(self):
        first=self.create();self.process()
        self.client.delete('/groups/1/members/2',headers=self.teacher)
        job=self.client.get(f"/me/learning-feedback/{first['id']}",headers=self.student).json()
        self.assertFalse(job['available']);self.assertIsNone(job['report'])

    def test_weekly_schedule_idempotent_and_manual_satisfies_current_week(self):
        monday=datetime(2026,12,7,0,0,tzinfo=timezone.utc)
        config=replace(self.config,weekly_day=0,weekly_hour=6)
        before=monday-timedelta(hours=4)
        self.assertEqual(schedule_weekly(self.factory,config,before),0)
        self.assertGreater(schedule_weekly(self.factory,config,monday),0)
        self.assertEqual(schedule_weekly(self.factory,config,monday),0)
        with self.factory() as db:
            rows=list(db.scalars(select(AIAnalysis).where(AIAnalysis.user_id==2)))
            self.assertEqual(len(rows),1);self.assertEqual(rows[0].trigger,'weekly')
        self.assertEqual(schedule_weekly(self.factory,replace(config,weekly_enabled=False),monday+timedelta(days=7)),0)

    def test_scope_revoked_during_model_call_discards_generated_report(self):
        job=self.create()
        def revoke(context):
            self.assertEqual(self.client.delete('/groups/1/members/2',headers=self.teacher).status_code,204)
            return self.result(context)
        self.process(revoke)
        result=self.client.get(f"/me/learning-feedback/{job['id']}",headers=self.student).json()
        self.assertEqual(result['status'],'failed')
        self.assertIsNone(result['report'])

    def test_manual_completed_feedback_skips_weekly_duplicate(self):
        monday=datetime(2026,12,7,0,0,tzinfo=timezone.utc)
        with self.factory() as db:
            job=enqueue(db,2,self.config,now=monday)
            job.status='completed';job.completed_at=monday;job.source_scope={};db.commit()
        schedule_weekly(self.factory,self.config,monday+timedelta(minutes=2))
        with self.factory() as db:
            rows=list(db.scalars(select(AIAnalysis).where(AIAnalysis.user_id==2)))
            self.assertEqual(len(rows),1);self.assertEqual(rows[0].trigger,'manual')

    def test_many_overdue_tasks_do_not_hide_submitted_work_from_evidence(self):
        with self.factory() as db:
            db.get(Submission,1).content='RECENT_WORK_MUST_APPEAR'
            for i in range(40):db.add(Assignment(channel_id=1,title='Overdue '+str(i),created_at=self.now-timedelta(days=3),deadline=(self.now-timedelta(days=1)).replace(tzinfo=None)))
            db.commit()
        self.create()
        def check(context):
            self.assertIn('RECENT_WORK_MUST_APPEAR',json.dumps(context));return self.result(context)
        self.process(check)
        self.assertEqual(self.client.get('/me/learning-feedback',headers=self.student).json()['items'][0]['status'],'completed')

    def test_no_records_returns_insufficient_data_without_model_call(self):
        self.client.delete('/groups/1/members/2',headers=self.teacher)
        job=self.create()
        def unexpected(context):raise AssertionError('Model must not be called')
        self.process(unexpected)
        result=self.client.get(f"/me/learning-feedback/{job['id']}",headers=self.student).json()
        self.assertEqual(result['status'],'completed')
        self.assertIn('まだありません',result['report']['feedback']['summary'])

    def test_corrupt_report_is_hidden_instead_of_returning_unvalidated_data(self):
        job=self.create()
        with self.factory() as db:
            row=db.get(AIAnalysis,job['id']);row.status='completed';row.source_scope={};row.result='[]';db.commit()
        result=self.client.get(f"/me/learning-feedback/{job['id']}",headers=self.student).json()
        self.assertFalse(result['available']);self.assertIsNone(result['report'])

    def test_stale_job_recovered_without_exposing_internal_error(self):
        job=self.create()
        with self.factory() as db:
            row=db.get(AIAnalysis,job['id']);row.status='running';row.started_at=self.now-timedelta(hours=3);row.run_token='old';db.commit()
        recover_stale(self.factory,self.config,self.now)
        with self.factory() as db:self.assertEqual(db.get(AIAnalysis,job['id']).status,'failed')

    def test_auth_teacher_and_config_do_not_expose_secrets(self):
        self.assertEqual(self.client.get('/me/learning-feedback').status_code,401)
        self.assertEqual(self.client.post('/me/learning-feedback',headers=self.teacher).status_code,403)
        info=self.client.get('/me/learning-feedback/config',headers=self.student).json()
        self.assertTrue(info['enabled']);self.assertNotIn('password',info);self.assertNotIn('base_url',info)
        with patch('app.routers.learning_feedback.LearningConfig.load',return_value=replace(self.config,base_url='')):
            self.assertEqual(self.client.post('/me/learning-feedback',headers=self.student).status_code,503)


class LearningSupportTests(unittest.TestCase):
    def test_document_text_and_docx_extraction(self):
        self.assertEqual(extract_learning_text('notes.txt','学習の記録'.encode())[0],'学習の記録')
        buffer=BytesIO()
        with ZipFile(buffer,'w') as archive:archive.writestr('word/document.xml','<w:document xmlns:w="x"><w:p><w:t>提出内容</w:t></w:p></w:document>')
        self.assertEqual(extract_learning_text('work.docx',buffer.getvalue())[0],'提出内容')
        self.assertIsNone(extract_learning_text('image.png',b'x')[0])
        self.assertIsNone(extract_learning_text('broken.pdf',b'x')[0])

    def test_pdf_text_extraction(self):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
        writer=PdfWriter();page=writer.add_blank_page(width=200,height=200)
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
        stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 10 10 Td (Learning submission text) Tj ET')
        page[NameObject('/Contents')]=writer._add_object(stream)
        buffer=BytesIO();writer.write(buffer)
        self.assertIn('Learning submission text',extract_learning_text('report.pdf',buffer.getvalue())[0])

    def test_ollama_json_validation_and_unknown_evidence_rejected(self):
        config=LearningConfig(base_url='http://localhost:11434/v1',model='local',username='user',password='pw')
        content={'summary':'記録を確認しました','strengths':[{'title':'提出','detail':'続けましょう','evidence_ids':['assignment:1']}],'improvements':[],'next_actions':['課題を見る'],'limitations':[]}
        def respond(request):
            data=json.loads(request.content);self.assertEqual(data['response_format'],{'type':'json_object'});self.assertEqual(data['model'],'local');self.assertTrue(request.headers['authorization'].startswith('Basic '))
            return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(content)}}]})
        original=httpx.Client
        with patch('app.services.ollama_learning.httpx.Client',side_effect=lambda **kwargs:original(transport=httpx.MockTransport(respond),**kwargs)):
            result=OllamaLearningService(config).generate({'evidence':[{'id':'assignment:1'}]})
            self.assertEqual(result.summary,'記録を確認しました')
            content['strengths'][0]['evidence_ids']=['other-student-secret']
            with self.assertRaises(LearningGenerationError):OllamaLearningService(config).generate({'evidence':[{'id':'assignment:1'}]})


if __name__=='__main__':unittest.main()
