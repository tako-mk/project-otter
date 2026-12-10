import unittest
from sqlalchemy.orm import Session
from app.models import SubjectMember
import test_groups

class ChannelMemberSettingsTests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def create(self):
        r = self.client.post('/subjects/1/channels', headers=self.teacher, json={'name':'Team','channel_type':'group','member_ids':[2]})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()['id']

    def update(self, channel, ids, expected=(2,), headers=None):
        return self.client.put(f'/channels/{channel}/members',headers=headers or self.teacher,json={'member_ids':ids,'expected_member_ids':list(expected)})

    def test_roster_contains_only_eligible_members_and_no_private_fields(self):
        channel=self.create()
        r=self.client.get(f'/channels/{channel}/members',headers=self.teacher)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['member_ids'],[2])
        candidates=r.json()['candidates']
        self.assertEqual({x['user_id'] for x in candidates},{1,2,3})
        self.assertTrue(next(x for x in candidates if x['user_id']==1)['automatic'])
        for row in candidates:self.assertEqual(set(row),{'user_id','username','user_type','automatic'})

    def test_only_teachers_can_manage_group_channels(self):
        channel=self.create()
        self.assertEqual(self.client.get(f'/channels/{channel}/members').status_code,401)
        for headers in (self.student,self.other_student,self.outsider):
            self.assertEqual(self.client.get(f'/channels/{channel}/members',headers=headers).status_code,403)
            self.assertEqual(self.update(channel,[3],headers=headers).status_code,403)
        self.assertEqual(self.client.get('/channels/2/members',headers=self.teacher).status_code,409)
        self.assertEqual(self.update(2,[],()).status_code,409)

    def test_swap_revokes_history_files_search_and_notifications(self):
        channel=self.create()
        upload=self.client.post('/files/upload',headers=self.teacher,files={'files':('secret.pdf',b'secret','application/pdf')}).json()[0]
        r=self.client.post(f'/channels/{channel}/posts',headers=self.teacher,json={'content':'classified','file_ids':[upload['id']]})
        self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(self.update(channel,[3]).json()['member_ids'],[3])
        for headers,code in ((self.student,403),(self.other_student,200)):
            for suffix in ('posts','posts/history','posts/sync','read-state'):
                self.assertEqual(self.client.get(f'/channels/{channel}/{suffix}',headers=headers).status_code,code)
            self.assertEqual(self.client.get(f"/files/{upload['id']}/download",headers=headers).status_code,code)
        self.assertEqual(self.client.get('/groups/1/search',headers=self.student,params={'q':'classified'}).json()['total'],0)
        self.assertEqual(self.client.get('/groups/1/search',headers=self.other_student,params={'q':'classified'}).json()['total'],1)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],0)
        self.client.post(f'/channels/{channel}/posts',headers=self.teacher,json={'content':'next'})
        self.assertEqual(self.client.get('/notifications/summary',headers=self.other_student).json()['unread_count'],1)
        self.assertEqual(self.client.get('/notifications/summary',headers=self.student).json()['unread_count'],0)

    def test_empty_selection_remains_private_and_teachers_stay(self):
        channel=self.create()
        self.assertEqual(self.update(channel,[]).json()['member_ids'],[])
        for headers in (self.student,self.other_student):
            self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=headers).status_code,403)
        self.assertEqual(self.client.get(f'/channels/{channel}/posts',headers=self.teacher).status_code,200)
        self.assertEqual(self.update(channel,[3],()).status_code,200)

    def test_stale_snapshot_cannot_overwrite_changes(self):
        channel=self.create()
        self.assertEqual(self.update(channel,[3]).status_code,200)
        self.assertEqual(self.update(channel,[]).status_code,409)
        self.assertEqual(self.client.get(f'/channels/{channel}/members',headers=self.teacher).json()['member_ids'],[3])

    def test_invalid_selection_never_changes_members(self):
        channel=self.create()
        for ids in ([5],[6],[999],[-1],[True],list(range(1,102))):
            self.assertEqual(self.update(channel,ids).status_code,422)
        self.assertEqual(self.client.put(f'/channels/{channel}/members',headers=self.teacher,json={'member_ids':[3],'expected_member_ids':[2],'user_id':1}).status_code,422)
        self.assertEqual(self.client.get(f'/channels/{channel}/members',headers=self.teacher).json()['member_ids'],[2])
        self.assertEqual(self.update(channel,[3,3],[2,2]).json()['member_ids'],[3])

    def test_departed_member_is_excluded_from_candidates_and_can_be_cleaned(self):
        channel=self.create()
        with Session(self.engine) as db:
            db.query(SubjectMember).filter_by(subject_id=1,user_id=2).delete();db.commit()
        data=self.client.get(f'/channels/{channel}/members',headers=self.teacher).json()
        self.assertEqual(data['member_ids'],[2])
        self.assertNotIn(2,[x['user_id'] for x in data['candidates']])
        self.assertEqual(self.update(channel,[2]).status_code,422)
        self.assertEqual(self.update(channel,[]).status_code,200)
