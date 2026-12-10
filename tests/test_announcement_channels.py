import unittest
from sqlalchemy import select, text, func
from sqlalchemy.orm import Session
import test_groups
from app.models import Channel, File, Notification, Post


class AnnouncementChannelTests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def create_channel(self):
        response=self.client.post('/subjects/1/channels',headers=self.teacher,json={'name':'お知らせ','channel_type':'announcement'})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()['id']

    def post(self,channel,headers=None,**body):
        return self.client.post(f'/channels/{channel}/posts',headers=headers or self.teacher,json=body or {'content':'連絡事項'})

    def test_teacher_creates_announcement_and_students_cannot_create_it(self):
        channel=self.create_channel()
        listed=self.client.get('/subjects/1/channels',headers=self.student).json()
        self.assertEqual(next(item['channel_type'] for item in listed if item['id']==channel),'announcement')
        self.assertEqual(self.client.post('/subjects/1/channels',headers=self.student,json={'name':'x','channel_type':'announcement'}).status_code,403)
        self.assertEqual(self.client.post('/subjects/1/channels',headers=self.teacher,json={'name':'x','channel_type':'unknown'}).status_code,422)

    def test_student_post_is_rejected_before_any_changes_or_attachment_link(self):
        channel=self.create_channel()
        file=self.client.post('/files/upload',headers=self.student,files={'files':('student.txt',b'text','text/plain')}).json()[0]
        for body in ({'content':'not allowed'},{'file_ids':[file['id']]}):
            self.assertEqual(self.post(channel,self.student,**body).status_code,403)
        with Session(self.engine) as db:
            self.assertEqual(db.get(Channel,channel).posts_version,0)
            self.assertIsNone(db.get(File,file['id']).post_id)
            self.assertEqual(db.scalar(select(func.count()).select_from(Post)),0)
            self.assertEqual(db.scalar(select(func.count()).select_from(Notification)),0)

    def test_students_read_posts_files_history_search_and_notifications(self):
        channel=self.create_channel()
        file=self.client.post('/files/upload',headers=self.teacher,files={'files':('notice.pdf',b'content','application/pdf')}).json()[0]
        created=self.post(channel,content='明日の予定を確認してください',file_ids=[file['id']])
        self.assertEqual(created.status_code,201,created.text)
        post=created.json()
        self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=self.student).json()[0]['id'],post['id'])
        snapshot=self.client.get(f'/channels/{channel}/posts/sync',headers=self.student)
        self.assertEqual(snapshot.status_code,200,snapshot.text)
        self.assertEqual(snapshot.json()['posts'][0]['files'][0]['id'],file['id'])
        history=self.client.get(f'/channels/{channel}/posts/history',headers=self.student)
        self.assertEqual(history.status_code,200)
        self.assertEqual(history.json()['posts'][0]['id'],post['id'])
        self.assertEqual(self.client.get(f"/files/{file['id']}/download",headers=self.student).status_code,200)
        options=self.client.get('/groups/1/search/channels',headers=self.student).json()
        self.assertIn(channel,[item['id'] for item in options])
        found=self.client.get('/groups/1/search',headers=self.student,params={'q':'channel:お知らせ notice.pdf'})
        self.assertEqual(found.status_code,200,found.text)
        self.assertEqual([item['post_id'] for item in found.json()['items']],[post['id']])
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],1)

    def test_teacher_edits_deletes_and_students_see_deltas_but_cannot_mutate(self):
        channel=self.create_channel();post=self.post(channel).json()
        self.assertEqual(self.client.patch(f"/posts/{post['id']}",headers=self.student,json={'content':'no'}).status_code,403)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}",headers=self.student).status_code,403)
        updated=self.client.patch(f"/posts/{post['id']}",headers=self.teacher,json={'content':'予定を変更しました','expected_version':post['change_version']})
        self.assertEqual(updated.status_code,200,updated.text)
        delta=self.client.get(f"/channels/{channel}/posts/sync",headers=self.student,params={'after':post['change_version']}).json()
        self.assertEqual(delta['posts'][0]['content'],'予定を変更しました')
        self.assertEqual(self.client.delete(f"/posts/{post['id']}",headers=self.teacher).status_code,204)
        delta=self.client.get(f"/channels/{channel}/posts/sync",headers=self.student,params={'after':updated.json()['change_version']}).json()
        self.assertEqual(delta['deleted_ids'],[post['id']])

    def test_student_cannot_mutate_even_if_they_own_an_old_announcement(self):
        channel=self.create_channel();post=self.post(channel).json()
        with self.engine.begin() as db:db.execute(text("UPDATE public.users SET user_type='student' WHERE id=1"))
        self.assertEqual(self.client.patch(f"/posts/{post['id']}",headers=self.teacher,json={'content':'no'}).status_code,403)
        self.assertEqual(self.client.delete(f"/posts/{post['id']}",headers=self.teacher).status_code,403)
        self.assertEqual(self.post(channel).status_code,403)
        self.assertEqual(self.client.get(f'/channels/{channel}/posts/sync',headers=self.teacher).status_code,200)

    def test_membership_required_and_existing_chat_assignment_rules_preserved(self):
        channel=self.create_channel()
        for headers in (self.outsider,self.new_student):
            self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=headers).status_code,403)
            self.assertEqual(self.post(channel,headers,content='no').status_code,403)
        self.assertEqual(self.post(2,self.student,content='student chat').status_code,201)
        self.assertEqual(self.post(1,self.teacher,content='not a post channel').status_code,409)
        self.assertEqual(self.client.post(f'/channels/{channel}/assignments',headers=self.teacher,json={'title':'not an assignment channel'}).status_code,409)


if __name__=='__main__':unittest.main()
