import json
import unittest
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, text, func
from sqlalchemy.orm import Session
import test_groups
from app.models import Channel, ChannelMember, File, GroupMember, Notification, Post, SubjectMember, User
from app.services.learning_config import LearningConfig
from app.services.learning_context import build_learning_context, scope_is_current


class GroupChannelTests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def create(self, ids=None, name="Team A"):
        response=self.client.post('/subjects/1/channels',headers=self.teacher,json={'name':name,'channel_type':'group','member_ids':ids if ids is not None else [2]})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()['id']

    def post(self, channel, headers=None, **payload):
        response=self.client.post(f'/channels/{channel}/posts',headers=headers or self.teacher,json=payload or {'content':'team content'})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def channel_ids(self, headers):
        response=self.client.get('/subjects/1/channels',headers=headers)
        self.assertEqual(response.status_code,200,response.text)
        return [item['id'] for item in response.json()]

    def test_selected_students_and_subject_teachers_only(self):
        channel=self.create([2,2])
        self.assertIn(channel,self.channel_ids(self.student))
        self.assertIn(channel,self.channel_ids(self.teacher))
        self.assertNotIn(channel,self.channel_ids(self.other_student))
        self.post(channel,self.student)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(ChannelMember).where(ChannelMember.channel_id==channel)),1)
        for headers in (self.other_student,self.outsider,self.new_student):
            for suffix in ('posts','posts/sync','posts/history','read-state'):
                self.assertEqual(self.client.get(f'/channels/{channel}/{suffix}',headers=headers).status_code,403)
            self.assertEqual(self.client.post(f'/channels/{channel}/posts',headers=headers,json={'content':'no'}).status_code,403)

    def test_class_member_outside_subject_cannot_be_selected_without_enrollment(self):
        response=self.client.post('/subjects/1/channels',headers=self.teacher,json={'name':'invalid','channel_type':'group','member_ids':[5]})
        self.assertEqual(response.status_code,422,response.text)
        with Session(self.engine) as db:
            self.assertIsNone(db.scalar(select(SubjectMember.id).where(SubjectMember.user_id==5,SubjectMember.subject_id==1)))
            db.add(SubjectMember(subject_id=1,user_id=5));db.commit()
        channel=self.create([5])
        from app.security import create_access_token
        headers={'Authorization':'Bearer '+create_access_token(5)}
        self.assertIn(channel,self.channel_ids(headers))
        self.post(channel,headers)
        self.post(channel)
        self.assertEqual(self.client.get('/notifications/summary',headers=headers).json()['unread_count'],1)

    def test_other_subject_teacher_is_not_automatic_but_enrolled_teacher_is(self):
        channel=self.create()
        self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=self.outsider).status_code,403)
        with Session(self.engine) as db:
            db.add_all([GroupMember(group_id=1,user_id=4),SubjectMember(subject_id=1,user_id=4)]);db.commit()
        self.assertIn(channel,self.channel_ids(self.outsider))
        self.post(channel,self.outsider)

    def test_creation_validates_current_class_and_payload(self):
        with Session(self.engine) as db: count=db.scalar(select(func.count()).select_from(Channel))
        for ids in ([],[5],[6],[4],[99999],[-1],[True]):
            response=self.client.post('/subjects/1/channels',headers=self.teacher,json={'name':'invalid','channel_type':'group','member_ids':ids})
            self.assertEqual(response.status_code,422,response.text)
        for body in ({'name':'invalid','channel_type':'group'},{'name':'invalid','channel_type':'chat','member_ids':[2]}):
            self.assertEqual(self.client.post('/subjects/1/channels',headers=self.teacher,json=body).status_code,422)
        self.assertEqual(self.client.post('/subjects/1/channels',headers=self.student,json={'name':'no','channel_type':'group','member_ids':[2]}).status_code,403)
        with Session(self.engine) as db:self.assertEqual(db.scalar(select(func.count()).select_from(Channel)),count)

    def test_private_posts_and_files_are_inaccessible_by_id_to_unselected_users(self):
        channel=self.create()
        file=self.client.post('/files/upload',headers=self.teacher,files={'files':('secret.pdf',b'private','application/pdf')}).json()[0]
        post=self.post(channel,file_ids=[file['id']],content='secret')
        for headers in (self.other_student,self.outsider):
            self.assertEqual(self.client.patch(f"/posts/{post['id']}",headers=headers,json={'content':'no'}).status_code,403)
            self.assertEqual(self.client.delete(f"/posts/{post['id']}",headers=headers).status_code,403)
            self.assertEqual(self.client.get(f"/files/{file['id']}/download",headers=headers).status_code,403)
            self.assertEqual(self.client.get(f"/files/{file['id']}/preview",headers=headers).status_code,403)
        self.assertEqual(self.client.get(f"/files/{file['id']}/download",headers=self.student).status_code,200)
        own=self.post(channel,self.student,content='my work')
        self.assertEqual(self.client.patch(f"/posts/{own['id']}",headers=self.student,json={'content':'revised'}).status_code,200)
        self.assertEqual(self.client.delete(f"/posts/{own['id']}",headers=self.student).status_code,204)

    def test_search_does_not_disclose_other_team_or_result_counts(self):
        a=self.create([2],'Alpha');b=self.create([3],'Beta')
        first=self.post(a,content='classified Alpha');self.post(b,content='classified Beta')
        options=self.client.get('/groups/1/search/channels',headers=self.student).json()
        self.assertIn(a,[item['id'] for item in options]);self.assertNotIn(b,[item['id'] for item in options])
        result=self.client.get('/groups/1/search',headers=self.student,params={'q':'classified'}).json()
        self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['post_id'],first['id'])
        self.assertEqual(self.client.get('/groups/1/search',headers=self.student,params={'q':'channel:Beta'}).status_code,422)

    def test_notification_delivery_and_legacy_notification_visibility_are_scoped(self):
        channel=self.create([2]);post=self.post(channel)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],1)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.other_student).json()['unread_count'],0)
        with Session(self.engine) as db:
            row=Notification(user_id=3,actor_id=1,channel_id=channel,post_id=post['id'],kind='post_created');db.add(row);db.commit();notification_id=row.id
        self.assertEqual(self.client.get('/notifications',headers=self.other_student).json()['items'],[])
        self.assertEqual(self.client.patch(f'/notifications/{notification_id}/read',headers=self.other_student).status_code,404)
        self.assertEqual(self.client.post(f'/channels/{channel}/read',headers=self.other_student,json={'through_id':notification_id}).status_code,403)

    def test_revoked_selection_or_class_membership_blocks_access_and_notifications(self):
        channel=self.create([2]);self.post(channel)
        with Session(self.engine) as db:
            db.query(ChannelMember).filter_by(channel_id=channel,user_id=2).delete();db.commit()
        self.assertNotIn(channel,self.channel_ids(self.student))
        self.assertEqual(self.client.get(f'/channels/{channel}/posts/sync',headers=self.student).status_code,403)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],0)
        with Session(self.engine) as db:
            db.add(ChannelMember(channel_id=channel,user_id=2));db.query(GroupMember).filter_by(group_id=1,user_id=2).delete();db.commit()
        self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=self.student).status_code,403)

    def test_ai_context_excludes_other_team_and_rechecks_saved_scope(self):
        a=self.create([2]);b=self.create([3],'Other team')
        self.post(a,content='ALLOWED_TEACHER_NOTE');self.post(a,self.student,content='MY_TEAM_WORK');self.post(b,content='PRIVATE_OTHER_TEAM_NOTE')
        now=datetime.now(timezone.utc)
        with Session(self.engine) as db:
            for post in db.scalars(select(Post)):post.created_at=now-timedelta(minutes=10)
            db.commit()
            context,scope,_=build_learning_context(db,db.get(User,2),LearningConfig(base_url='http://example.invalid/v1',model='test'),now-timedelta(days=28),now)
            value=json.dumps(context)
            self.assertIn('ALLOWED_TEACHER_NOTE',value);self.assertIn('MY_TEAM_WORK',value);self.assertNotIn('PRIVATE_OTHER_TEAM_NOTE',value)
            self.assertTrue(scope_is_current(db,2,scope))
            db.query(ChannelMember).filter_by(channel_id=a,user_id=2).delete();db.commit()
            self.assertFalse(scope_is_current(db,2,scope))

    def test_subject_revocation_removes_private_access_notifications_and_ai_context(self):
        channel=self.create([2]);self.post(channel,content='SELECTED_PRIVATE_NOTE');self.post(2,content='NORMAL_SUBJECT_SECRET')
        now=datetime.now(timezone.utc)
        with Session(self.engine) as db:
            for post in db.scalars(select(Post)):post.created_at=now-timedelta(minutes=10)
            db.query(SubjectMember).filter_by(subject_id=1,user_id=2).delete();db.commit()
            context,_,_=build_learning_context(db,db.get(User,2),LearningConfig(base_url='http://example.invalid/v1',model='test'),now-timedelta(days=28),now)
            value=json.dumps(context)
            self.assertNotIn('SELECTED_PRIVATE_NOTE',value);self.assertNotIn('NORMAL_SUBJECT_SECRET',value)
            self.assertEqual(context['metrics'],[])
        self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=self.student).status_code,403)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],0)


if __name__=='__main__':unittest.main()
