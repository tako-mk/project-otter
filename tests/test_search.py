import unittest
from sqlalchemy import text
import test_groups


class SearchAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def sql(self, sql):
        with self.engine.begin() as db:
            db.execute(text(sql))

    def create(self, content="資料を確認してください", channel=2):
        response = self.client.post(f"/channels/{channel}/posts", headers=self.student, json={"content":content})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def search(self, query="", headers=None, **params):
        response = self.client.get("/groups/1/search",headers=headers or self.student,params={"q":query,**params})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def options(self):
        response = self.client.get('/groups/1/search/channels',headers=self.student)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_search_matches_post_or_attached_filename_without_duplicate_rows(self):
        post=self.create()
        files=self.client.post('/files/upload',headers=self.student,files=[('files',('Lesson.PDF',b'a')),('files',('Lesson-notes.pdf',b'b'))]).json()
        self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'file_ids':[f['id'] for f in files]})
        self.assertEqual(self.search('資料')['total'],1)
        result=self.search('lesson')['items'][0]
        self.assertEqual(result['post_id'],post['id'])
        self.assertEqual(len(result['files']),2)
        self.assertNotIn('path',result['files'][0])
        self.assertEqual(self.search('lesson 資料')['total'],1)
        self.assertEqual(self.search('missing')['total'],0)
        self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'file_ids':[]})
        self.assertEqual(self.search('lesson')['total'],0)

    def test_channel_filter_auto_token_and_removing_it_restores_class_scope(self):
        self.sql("UPDATE public.channels SET name='連絡' WHERE id=2")
        self.sql("INSERT INTO public.channels (id,subject_id,name,channel_type) VALUES (5,1,'雑談','chat')")
        one=self.create();two=self.create(channel=5)
        option=next(c for c in self.options() if c['id']==2)
        self.assertEqual(option['query_token'],'channel:連絡')
        filtered=self.search(option['query_token']+' 資料')
        self.assertEqual([p['post_id'] for p in filtered['items']],[one['id']])
        self.assertEqual(filtered['channel']['id'],2)
        self.assertEqual(self.search('資料')['total'],2)
        self.assertEqual(self.search('channel:雑談')['items'][0]['post_id'],two['id'])

    def test_duplicate_channel_names_quoted_names_and_ids_are_unambiguous(self):
        self.sql("UPDATE public.channels SET name='連絡' WHERE id=2")
        self.sql("INSERT INTO public.subjects (id,group_id,name) VALUES (3,1,'英語')")
        self.sql("INSERT INTO public.subject_members (subject_id,user_id) VALUES (3,2)")
        self.sql("INSERT INTO public.channels (id,subject_id,name,channel_type) VALUES (5,3,'連絡','chat')")
        self.create();self.create(channel=5)
        response=self.client.get('/groups/1/search',headers=self.student,params={'q':'channel:連絡'})
        self.assertEqual(response.status_code,422)
        for option in self.options():
            self.assertEqual(self.search(option['query_token'])['channel']['id'],option['id'])
        self.sql("UPDATE public.subjects SET name='Subject' WHERE id=3")
        options=self.options()
        self.assertTrue(all('<#' in c['query_token'] for c in options))
        for option in options:
            self.assertEqual(self.search(option['query_token'])['total'],1)
        self.sql("UPDATE public.channels SET name='連絡 チャネル' WHERE id=5")
        option=next(c for c in self.options() if c['id']==5)
        self.assertIn('"',option['query_token'])
        self.assertEqual(self.search(option['query_token'])['channel']['id'],5)

    def test_class_scope_does_not_include_other_subjects_groups_or_descendants(self):
        self.create()
        self.sql("UPDATE public.channels SET channel_type='chat' WHERE id=3")
        self.sql("INSERT INTO public.posts (channel_id,user_id,content) VALUES (3,1,'秘密の資料')")
        self.sql("INSERT INTO public.groups (id,name,parent_id) VALUES (2,'Child',1)")
        self.sql("INSERT INTO public.subjects (id,group_id,name) VALUES (3,2,'Child subject')")
        self.sql("INSERT INTO public.group_members (user_id,group_id) VALUES (2,2)")
        self.sql("INSERT INTO public.subject_members (user_id,subject_id) VALUES (2,3)")
        self.sql("INSERT INTO public.channels (id,subject_id,name,channel_type) VALUES (5,3,'Child chat','chat')")
        self.create('子グループの資料',channel=5)
        self.assertEqual(self.search('資料')['total'],1)
        self.assertEqual([c['id'] for c in self.options()],[2])
        self.assertEqual(self.client.get('/groups/2/search',headers=self.student).json()['total'],1)
        self.assertEqual(self.client.get('/groups/1/search',headers=self.student,params={'q':'channel:<#5>'}).status_code,422)

    def test_keywords_phrases_literal_wildcards_and_pagination(self):
        first=self.create('100%_done Alpha Beta')
        second=self.create('alpha other beta')
        self.assertEqual(self.search('ALPHA beta')['total'],2)
        self.assertEqual(self.search('"Alpha Beta"')['total'],1)
        self.assertEqual(self.search('%_')['total'],1)
        self.assertEqual(self.search('',limit=1)['items'][0]['post_id'],second['id'])
        self.assertEqual(self.search('',limit=1,offset=1)['items'][0]['post_id'],first['id'])
        self.assertEqual(self.search('',offset=100)['items'],[])
        for query in ('channel:', 'channel:a channel:b', '"unclosed', 'channel:<#999>'):
            self.assertEqual(self.client.get('/groups/1/search',headers=self.student,params={'q':query}).status_code,422)

    def test_deleted_targets_and_lost_memberships_are_excluded(self):
        post=self.create()
        for table, record_id in (('posts',post['id']),('channels',2),('subjects',1)):
            self.sql(f'UPDATE public.{table} SET deleted_at=CURRENT_TIMESTAMP WHERE id={record_id}')
            self.assertEqual(self.search()['total'],0)
            self.sql(f'UPDATE public.{table} SET deleted_at=NULL WHERE id={record_id}')
        self.sql('DELETE FROM public.subject_members WHERE user_id=2')
        self.assertEqual(self.search()['total'],0)
        self.sql('DELETE FROM public.group_members WHERE user_id=2')
        self.assertEqual(self.client.get('/groups/1/search',headers=self.student).status_code,403)
        self.assertEqual(self.client.get('/groups/1/search/channels',headers=self.student).status_code,403)

    def test_apostrophes_and_escaped_channel_names_round_trip(self):
        from sqlalchemy.orm import Session
        from app.models import Channel
        with Session(self.engine) as db:
            db.get(Channel, 2).name = '先生の "A" channel / teacher\'s'
            db.commit()
        self.create("don't forget")
        self.assertEqual(self.search("don't")['total'], 1)
        option = self.options()[0]
        self.assertEqual(self.search(option['query_token'] + " don't")['channel']['id'], 2)

    def test_auth_validation_and_no_submission_file_search(self):
        self.create()
        self.assertEqual(self.client.get('/groups/1/search').status_code,401)
        self.assertEqual(self.client.get('/groups/1/search',headers=self.outsider).status_code,403)
        self.assertEqual(self.search(headers=self.teacher)['total'],1)
        for params in ({'limit':101},{'offset':-1},{'q':'x'*501}):
            self.assertEqual(self.client.get('/groups/1/search',headers=self.student,params=params).status_code,422)
        file=self.client.post('/files/upload',headers=self.student,files={'files':('hidden-submission.pdf',b'a')}).json()[0]
        self.client.post('/assignments/3/submissions',headers=self.student,json={'file_ids':[file['id']]})
        self.assertEqual(self.search('hidden-submission')['total'],0)
        self.assertEqual(self.search('hidden-submission',headers=self.other_student)['total'],0)


if __name__=='__main__': unittest.main()
