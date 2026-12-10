import unittest
from sqlalchemy import select
from sqlalchemy.orm import Session
import test_groups
from app.models import User
from app.security import verify_password


class RegistrationTests(unittest.TestCase):
    setUp = test_groups.GroupAPITests.setUp
    tearDown = test_groups.GroupAPITests.tearDown

    def register_account(self, role=None, suffix="new"):
        body={"username":"New "+suffix,"email":suffix+"@example.invalid","password":"test-registration-password"}
        if role is not None: body["user_type"]=role
        response=self.client.post('/auth/register',json=body)
        self.assertEqual(response.status_code,200,response.text)
        login=self.client.post('/auth/login',json={"email":body['email'],"password":body['password']})
        self.assertEqual(login.status_code,200,login.text)
        return {"Authorization":"Bearer "+login.json()['access_token']},body

    def test_teacher_can_register_login_create_class_and_invite(self):
        headers,body=self.register_account('teacher','teacher-new')
        profile=self.client.get('/auth/me',headers=headers).json()
        self.assertEqual(profile['user_type'],'teacher')
        with Session(self.engine) as db:
            user=db.scalar(select(User).where(User.email==body['email']))
            self.assertNotEqual(user.password_hash,body['password'])
            self.assertTrue(verify_password(body['password'],user.password_hash))
        group=self.client.post('/groups',headers=headers,json={'name':'New class'})
        self.assertEqual(group.status_code,201,group.text)
        invitation=self.client.post(f"/groups/{group.json()['id']}/invitations",headers=headers,json={})
        self.assertEqual(invitation.status_code,201,invitation.text)
        self.assertIn('code',invitation.json())

    def test_student_default_and_explicit_student_cannot_create_class(self):
        for role,suffix in ((None,'default-student'),('student','explicit-student')):
            headers,_=self.register_account(role,suffix)
            self.assertEqual(self.client.get('/auth/me',headers=headers).json()['user_type'],'student')
            self.assertEqual(self.client.post('/groups',headers=headers,json={'name':'Not allowed'}).status_code,403)

    def test_student_member_cannot_create_list_or_revoke_invites(self):
        teacher,_=self.register_account('teacher','class-owner')
        student,_=self.register_account('student','class-student')
        group=self.client.post('/groups',headers=teacher,json={'name':'Class'}).json()
        invitation=self.client.post(f"/groups/{group['id']}/invitations",headers=teacher,json={}).json()
        joined=self.client.post('/group-invitations/join',headers=student,json={'code':invitation['code']})
        self.assertEqual(joined.status_code,200,joined.text)
        for method,path,body in (
            ('POST',f"/groups/{group['id']}/invitations",{}),
            ('GET',f"/groups/{group['id']}/invitations",None),
            ('DELETE',f"/groups/{group['id']}/invitations/{invitation['id']}",None),
        ):
            self.assertEqual(self.client.request(method,path,headers=student,json=body).status_code,403)

    def test_teacher_has_no_access_to_unjoined_class_and_invalid_roles_rejected(self):
        teacher,_=self.register_account('teacher','unjoined-teacher')
        self.assertEqual(self.client.post('/groups/1/invitations',headers=teacher,json={}).status_code,403)
        for role in ('admin','Teacher','',None):
            response=self.client.post('/auth/register',json={'username':'bad','email':'bad@example.invalid','password':'test-registration-password','user_type':role})
            self.assertEqual(response.status_code,422,response.text)


if __name__=='__main__': unittest.main()
