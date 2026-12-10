import unittest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Channel, Post
import test_groups


class LivePostAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def create(self, content="First"):
        response = self.client.post('/channels/2/posts',headers=self.student,json={'content':content})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def sync(self, after=None, headers=None):
        response = self.client.get('/channels/2/posts/sync',headers=headers or self.student,params={} if after is None else {'after':after})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_snapshot_and_empty_delta_then_new_post(self):
        self.assertEqual(self.sync(),{'cursor':0,'posts':[],'deleted_ids':[],'has_more':False,'oldest_id':None,'newest_id':None,'has_older':False,'has_newer':False})
        first=self.create()
        snapshot=self.sync()
        self.assertEqual(snapshot['cursor'],first['change_version'])
        self.assertEqual(snapshot['posts'],[first])
        self.assertEqual(self.sync(snapshot['cursor'])['posts'],[])
        second=self.create('Second')
        delta=self.sync(snapshot['cursor'])
        self.assertEqual(delta['posts'],[second])
        self.assertGreater(second['change_version'],first['change_version'])

    def test_edit_attachment_change_and_soft_delete_are_deltas(self):
        post=self.create(); version=post['change_version']
        file=self.client.post('/files/upload',headers=self.student,files={'files':('file.pdf',b'a')}).json()[0]
        edited=self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'file_ids':[file['id']],'expected_version':version}).json()
        self.assertEqual(self.sync(version)['posts'][0]['files'][0]['id'],file['id'])
        self.client.delete(f"/posts/{post['id']}",headers=self.student)
        delta=self.sync(edited['change_version'])
        self.assertEqual(delta['posts'],[])
        self.assertEqual(delta['deleted_ids'],[post['id']])
        self.assertEqual(self.sync()['posts'],[])

    def test_multiple_edits_coalesce_to_latest_state(self):
        post=self.create()
        for content in ('Changed once','Changed twice'):
            self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'content':content})
        delta=self.sync(post['change_version'])
        self.assertEqual(len(delta['posts']),1)
        self.assertEqual(delta['posts'][0]['content'],'Changed twice')
        self.assertEqual(delta['cursor'],3)

    def test_stale_expected_version_does_not_overwrite_newer_post(self):
        post=self.create()
        response=self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'content':'Updated','expected_version':post['change_version']})
        self.assertEqual(response.status_code,200)
        response=self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'content':'Stale','expected_version':post['change_version']})
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.sync()['posts'][0]['content'],'Updated')
        self.assertEqual(self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'expected_version':2}).status_code,422)

    def test_delta_batches_do_not_skip_changes(self):
        with self.engine.begin() as db:
            for version in range(1,206):
                db.exec_driver_sql('INSERT INTO public.posts (channel_id,user_id,content,change_version) VALUES (2,2,?,?)',(str(version),version))
            db.exec_driver_sql('UPDATE public.channels SET posts_version=205 WHERE id=2')
        first=self.sync(0)
        self.assertEqual(len(first['posts']),200)
        self.assertTrue(first['has_more'])
        self.assertEqual(first['cursor'],200)
        second=self.sync(first['cursor'])
        self.assertEqual(len(second['posts']),5)
        self.assertFalse(second['has_more'])
        self.assertEqual(second['cursor'],205)

    def test_legacy_zero_version_posts_are_in_initial_snapshot(self):
        with self.engine.begin() as db:
            db.exec_driver_sql("INSERT INTO public.posts (channel_id,user_id,content) VALUES (2,2,'Legacy')")
        self.assertEqual(self.sync()['posts'][0]['content'],'Legacy')
        self.assertEqual(self.sync(0)['posts'],[])
        post=self.sync()['posts'][0]
        self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'content':'Now tracked','expected_version':0})
        self.assertEqual(self.sync(0)['posts'][0]['content'],'Now tracked')

    def test_missing_membership_deleted_ancestors_and_auth_are_checked_every_poll(self):
        self.create()
        self.assertEqual(self.client.get('/channels/2/posts/sync').status_code,401)
        self.assertEqual(self.client.get('/channels/2/posts/sync',headers=self.outsider).status_code,403)
        self.assertEqual(self.client.get('/channels/1/posts/sync',headers=self.student).status_code,409)
        for table, record_id in (('channels',2),('subjects',1),('groups',1)):
            with self.engine.begin() as db:db.exec_driver_sql(f'UPDATE public.{table} SET deleted_at=CURRENT_TIMESTAMP WHERE id=?',(record_id,))
            self.assertIn(self.client.get('/channels/2/posts/sync',headers=self.student).status_code,(403,404))
            with self.engine.begin() as db:db.exec_driver_sql(f'UPDATE public.{table} SET deleted_at=NULL WHERE id=?',(record_id,))
        self.client.delete('/groups/1/members/2',headers=self.teacher)
        self.assertEqual(self.client.get('/channels/2/posts/sync',headers=self.student).status_code,403)

    def test_failed_mutation_keeps_channel_cursor_unchanged_and_validates_cursor(self):
        post=self.create()
        response=self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'file_ids':[9999]})
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.sync()['cursor'],post['change_version'])
        self.assertEqual(self.client.get('/channels/2/posts/sync',headers=self.student,params={'after':100}).status_code,409)
        self.assertEqual(self.client.get('/channels/2/posts/sync',headers=self.student,params={'after':-1}).status_code,422)
        self.assertEqual(self.client.get('/channels/2/posts/sync',headers=self.student,params={'after':9223372036854775808}).status_code,422)


if __name__=='__main__': unittest.main()
