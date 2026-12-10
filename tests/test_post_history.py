import unittest
from sqlalchemy.orm import Session
from app.models import File, Post
import test_groups


class PostHistoryAPITests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def seed(self, count=125):
        with self.engine.begin() as db:
            for value in range(1,count+1):
                db.exec_driver_sql('INSERT INTO public.posts (id,channel_id,user_id,content,change_version) VALUES (?,2,2,?,?)',(value,str(value),value))
            db.exec_driver_sql('UPDATE public.channels SET posts_version=? WHERE id=2',(count,))

    def history(self, **params):
        response=self.client.get('/channels/2/posts/history',headers=self.student,params=params)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_initial_snapshot_is_latest_fifty_and_keeps_sync_cursor(self):
        self.seed()
        response=self.client.get('/channels/2/posts/sync',headers=self.student)
        page=response.json()
        self.assertEqual(len(page['posts']),50)
        self.assertEqual([p['id'] for p in page['posts']],list(range(76,126)))
        self.assertEqual((page['oldest_id'],page['newest_id'],page['cursor']),(76,125,125))
        self.assertTrue(page['has_older']);self.assertFalse(page['has_newer'])
        self.assertFalse(page['has_more'])

    def test_older_pages_use_id_cursor_without_gaps_or_duplicates(self):
        self.seed()
        first=self.history()
        second=self.history(before_id=first['oldest_id'])
        third=self.history(before_id=second['oldest_id'])
        self.assertEqual([p['id'] for p in second['posts']],list(range(26,76)))
        self.assertEqual([p['id'] for p in third['posts']],list(range(1,26)))
        self.assertFalse(third['has_older']);self.assertTrue(third['has_newer'])
        self.client.post('/channels/2/posts',headers=self.student,json={'content':'New arrival'})
        repeated=self.history(before_id=76)
        self.assertEqual([p['id'] for p in repeated['posts']],[p['id'] for p in second['posts']])

    def test_around_target_and_forward_pages_are_bounded(self):
        self.seed()
        around=self.history(around_id=40)
        self.assertEqual(len(around['posts']),50)
        self.assertIn(40,[p['id'] for p in around['posts']])
        self.assertTrue(around['has_older']);self.assertTrue(around['has_newer'])
        forward=self.history(after_id=around['newest_id'])
        self.assertEqual(forward['posts'][0]['id'],around['newest_id']+1)
        last=self.history(after_id=forward['newest_id'])
        self.assertEqual(last['newest_id'],125);self.assertFalse(last['has_newer'])
        self.assertEqual(self.history(around_id=1,limit=1)['posts'][0]['id'],1)

    def test_deleted_posts_are_skipped_and_missing_or_foreign_target_is_404(self):
        self.seed()
        with self.engine.begin() as db:
            db.exec_driver_sql('UPDATE public.posts SET deleted_at=CURRENT_TIMESTAMP WHERE id IN (40,80,100)')
            db.exec_driver_sql("INSERT INTO public.posts (id,channel_id,user_id,content) VALUES (126,3,1,'Hidden')")
        page=self.history()
        self.assertEqual(len(page['posts']),50)
        self.assertNotIn(100,[p['id'] for p in page['posts']])
        for target in (40,126,9999):
            self.assertEqual(self.client.get('/channels/2/posts/history',headers=self.student,params={'around_id':target}).status_code,404)

    def test_files_in_page_only_and_empty_channel(self):
        self.assertEqual(self.history()['posts'],[])
        self.seed()
        with Session(self.engine) as db:
            db.add_all([File(post_id=1,uploaded_by=2,filename='old.pdf',path='attachments/2/old'),File(post_id=125,uploaded_by=2,filename='new.pdf',path='attachments/2/new')]);db.commit()
        page=self.history()
        self.assertEqual(page['posts'][-1]['files'][0]['filename'],'new.pdf')
        older=self.history(around_id=1,limit=1)
        self.assertEqual(older['posts'][0]['files'][0]['filename'],'old.pdf')
        self.assertEqual(self.history(before_id=1)['posts'],[])
        self.assertFalse(self.history(before_id=1)['has_older'])
        self.assertEqual(self.history(after_id=125)['posts'],[])
        self.assertFalse(self.history(after_id=125)['has_newer'])

    def test_new_post_and_old_post_edit_remain_available_as_deltas(self):
        self.seed()
        initial=self.client.get('/channels/2/posts/sync',headers=self.student).json()
        self.client.patch('/posts/1',headers=self.student,json={'content':'Edited old message','expected_version':1})
        self.client.post('/channels/2/posts',headers=self.student,json={'content':'Newest'})
        delta=self.client.get('/channels/2/posts/sync',headers=self.student,params={'after':initial['cursor']}).json()
        self.assertEqual([p['id'] for p in delta['posts']],[1,126])
        around=self.history(around_id=1)
        self.assertEqual(around['posts'][0]['content'],'Edited old message')

    def test_initial_page_can_show_rows_newer_than_saved_cursor_without_missing_replay(self):
        self.seed(55)
        # Model a mutation committed between reading the cursor and reading the page.
        with self.engine.begin() as db:
            db.exec_driver_sql('UPDATE public.channels SET posts_version=1 WHERE id=2')
        page=self.client.get('/channels/2/posts/sync',headers=self.student).json()
        self.assertEqual(page['cursor'],1)
        self.assertEqual([p['id'] for p in page['posts']],list(range(6,56)))
        self.assertTrue(page['has_older'])
        with self.engine.begin() as db:
            db.exec_driver_sql('UPDATE public.channels SET posts_version=55 WHERE id=2')
        replay=self.client.get('/channels/2/posts/sync',headers=self.student,params={'after':page['cursor']}).json()
        self.assertEqual(replay['cursor'],55)
        self.assertEqual(replay['posts'][-1]['id'],55)

    def test_access_and_parameter_validation(self):
        self.seed()
        self.assertEqual(self.client.get('/channels/2/posts/history').status_code,401)
        self.assertEqual(self.client.get('/channels/2/posts/history',headers=self.outsider).status_code,403)
        self.assertEqual(self.client.get('/channels/3/posts/history',headers=self.student).status_code,403)
        self.assertEqual(self.client.get('/channels/1/posts/history',headers=self.student).status_code,409)
        for params in ({'limit':0},{'limit':101},{'before_id':0},{'after_id':-1},{'around_id':0},{'before_id':20,'after_id':30},{'around_id':1,'before_id':20}):
            self.assertEqual(self.client.get('/channels/2/posts/history',headers=self.student,params=params).status_code,422)
        self.client.delete('/groups/1/members/2',headers=self.teacher)
        self.assertEqual(self.client.get('/channels/2/posts/history',headers=self.student).status_code,403)


if __name__=='__main__':unittest.main()
