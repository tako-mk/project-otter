import json
from datetime import timedelta,timezone
from sqlalchemy import and_,case,func,or_,select
from app.models import Assignment,Channel,File,GroupMember,Post,Subject,SubjectMember,Submission,SubmissionFeedback,User
from app.services.assignments import JAPAN_TIME
from app.services.membership import member_subject_ids, visible_channel_ids


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def build_learning_context(db,user,config,start,end):
    subjects=db.scalars(select(Subject).where(Subject.id.in_(member_subject_ids(user.id))).order_by(Subject.id.desc()).limit(31)).all()
    subject_limited=len(subjects)>30;subjects=subjects[:30]
    scope_ids=[subject.id for subject in subjects]
    latest=select(Submission.id.label('id'),Submission.assignment_id,func.row_number().over(partition_by=Submission.assignment_id,order_by=(Submission.created_at.desc(),Submission.id.desc())).label('rank')).where(Submission.student_id==user.id,Submission.created_at<=end).subquery()
    end_jst=end.astimezone(JAPAN_TIME).replace(tzinfo=None)
    start_jst=start.astimezone(JAPAN_TIME).replace(tzinfo=None)
    rows=db.execute(select(Assignment,Channel,Subject,Submission,SubmissionFeedback)
        .join(Channel,Channel.id==Assignment.channel_id).join(Subject,Subject.id==Channel.subject_id)
        .outerjoin(latest,and_(latest.c.assignment_id==Assignment.id,latest.c.rank==1))
        .outerjoin(Submission,Submission.id==latest.c.id).outerjoin(SubmissionFeedback,SubmissionFeedback.submission_id==Submission.id)
        .where(Subject.id.in_(scope_ids),Channel.id.in_(visible_channel_ids(user.id)),Channel.deleted_at.is_(None),Assignment.deleted_at.is_(None),Assignment.created_at<=end,Channel.channel_type=="assignment",
            or_(Assignment.created_at>=start,Assignment.deadline>=start_jst,Submission.created_at>=start,and_(Assignment.deadline<start_jst,Submission.id.is_(None))))
        .order_by(Assignment.created_at.desc(),Assignment.id.desc()).limit(1001)).all()
    limited=len(rows)>1000;rows=rows[:1000];assignment_ids=[row[0].id for row in rows]
    cohort_subjects=select(SubjectMember.user_id).where(SubjectMember.subject_id==Subject.id).correlate(Subject)
    cohort_groups=select(GroupMember.user_id).where(GroupMember.group_id==Subject.group_id).correlate(Subject)
    cohorts=dict(db.execute(select(Subject.id,func.count(User.id)).select_from(Subject).join(User,and_(User.user_type=='student',User.id!=user.id))
        .where(Subject.id.in_(scope_ids),User.id.in_(cohort_subjects),User.id.in_(cohort_groups)).group_by(Subject.id)).all())
    peer_counts={}
    if assignment_ids:
        peer_counts=dict(db.execute(select(Assignment.id,func.count(func.distinct(Submission.student_id))).select_from(Assignment)
            .join(Channel,Channel.id==Assignment.channel_id).join(Subject,Subject.id==Channel.subject_id)
            .join(Submission,and_(Submission.assignment_id==Assignment.id,Submission.created_at<=end))
            .join(User,and_(User.id==Submission.student_id,User.user_type=='student',User.id!=user.id))
            .where(Assignment.id.in_(assignment_ids),User.id.in_(cohort_subjects),User.id.in_(cohort_groups)).group_by(Assignment.id)).all())
    metrics={}
    for assignment,channel,subject,submission,feedback in rows:
        metric=metrics.setdefault(subject.id,{'subject_id':subject.id,'subject_name':subject.name,'assignments':0,'submitted':0,'due_assignments':0,'due_submitted':0,'late_submissions':0,'returned_scores':[], '_peer_submitted':0})
        metric['assignments']+=1;metric['submitted']+=int(submission is not None)
        due=assignment.deadline is not None and assignment.deadline<=end_jst
        if due:
            metric['due_assignments']+=1;metric['due_submitted']+=int(submission is not None);metric['_peer_submitted']+=peer_counts.get(assignment.id,0)
        if submission and assignment.deadline and as_utc(submission.created_at)>assignment.deadline.replace(tzinfo=JAPAN_TIME): metric['late_submissions']+=1
        if feedback and feedback.returned_at and as_utc(feedback.returned_at)<=end and feedback.published_score is not None and feedback.published_max_points:
            metric['returned_scores'].append(round(feedback.published_score/feedback.published_max_points*100,1))
    for subject_id,metric in metrics.items():
        count=cohorts.get(subject_id,0);due=metric['due_assignments'];peer=metric.pop('_peer_submitted')
        metric['due_completion_rate']=round(metric['due_submitted']/due*100,1) if due else None
        metric['peer_completion_rate']=round(peer/(count*due)*100,1) if due and count>=config.min_peers else None
        metric['comparison_students']=count if count>=config.min_peers else None
        grades=metric.pop('returned_scores');metric['graded_assignments']=len(grades);metric['average_released_score_rate']=round(sum(grades)/len(grades),1) if grades else None
    post_budget=max(1000,int(config.context_chars*0.15))
    remaining=max(1000,config.context_chars-12000-post_budget)
    def excerpt(value,maximum):
        nonlocal remaining
        text=(value or '')[:max(0,min(maximum,remaining))];remaining-=len(text);return text
    evidence=[];assign_refs=[];submission_refs=[];attachments=[]
    recent=sorted(rows,key=lambda row:(-as_utc(row[0].created_at).timestamp(),-row[0].id))
    pending=[row for row in recent if row[3] is None and row[0].deadline and row[0].deadline<=end_jst]
    selected=pending[:10]
    selected_ids={row[0].id for row in selected}
    selected+= [row for row in recent if row[0].id not in selected_ids and row not in pending][:30-len(selected)]
    selected_ids={row[0].id for row in selected}
    selected+= [row for row in recent if row[0].id not in selected_ids][:30-len(selected)]
    for assignment,channel,subject,submission,feedback in selected:
        item={'id':'assignment:'+str(assignment.id),'assignment_id':assignment.id,'subject_id':subject.id,'subject_name':subject.name,'title':assignment.title,'description':excerpt(assignment.description,300),'deadline_jst':assignment.deadline.isoformat() if assignment.deadline else None,'submitted':submission is not None}
        assign_refs.append(assignment.id)
        if submission:
            submission_refs.append(submission.id)
            previous=db.scalar(select(Submission).where(Submission.assignment_id==assignment.id,Submission.student_id==user.id,Submission.id!=submission.id,Submission.created_at<=end).order_by(Submission.created_at.desc(),Submission.id.desc()).limit(1))
            if previous:
                submission_refs.append(previous.id)
                item['previous_submission']={'id':previous.id,'submitted_at':as_utc(previous.created_at).isoformat(),'content':excerpt(previous.content,700)}
                previous_feedback=db.get(SubmissionFeedback,previous.id)
                if previous_feedback and previous_feedback.returned_at and as_utc(previous_feedback.returned_at)<=end:
                    item['previous_released_feedback']={'comment':excerpt(previous_feedback.published_comment,300),'score':previous_feedback.published_score,'max_points':previous_feedback.published_max_points}
            item['submission']={'id':submission.id,'submitted_at':as_utc(submission.created_at).isoformat(),'content':excerpt(submission.content,1400)}
            if feedback and feedback.returned_at and as_utc(feedback.returned_at)<=end:
                item['released_feedback']={'comment':excerpt(feedback.published_comment,500),'score':feedback.published_score,'max_points':feedback.published_max_points}
            for file in db.scalars(select(File).where(File.submission_id==submission.id).order_by(File.id)):
                if len(attachments)<8: attachments.append({'file_id':file.id,'filename':file.filename,'path':file.path,'evidence_id':item['id']})
        evidence.append(item)
    post_query=select(Post,User.user_type,Subject.id,Subject.name).join(Channel,Channel.id==Post.channel_id).join(Subject,Subject.id==Channel.subject_id).join(User,User.id==Post.user_id).where(
        Subject.id.in_(scope_ids),Channel.id.in_(visible_channel_ids(user.id)),Channel.deleted_at.is_(None),Post.deleted_at.is_(None),Post.created_at>=start,Post.created_at<=end,
        or_(Post.user_id==user.id,User.user_type=='teacher'))
    own_posts=db.execute(post_query.where(Post.user_id==user.id).order_by(Post.id.desc()).limit(21)).all()
    teacher_posts=db.execute(post_query.where(User.user_type=='teacher',Post.user_id!=user.id).order_by(Post.id.desc()).limit(21)).all()
    posts=own_posts[:20]+teacher_posts[:20]
    remaining+=post_budget
    post_refs=[]
    for post,role,subject_id,name in posts[:40]:
        text=excerpt(post.content,250)
        if not text:continue
        post_refs.append(post.id)
        evidence.append({'id':'post:'+str(post.id),'subject_id':subject_id,'subject_name':name,'role':'self' if post.user_id==user.id else 'teacher','created_at':as_utc(post.created_at).isoformat(),'content':text})
    used=sorted({item['subject_id'] for item in evidence}|set(metrics))
    context={'period_start':start.isoformat(),'period_end':end.isoformat(),'metrics':list(metrics.values()),'evidence':evidence,
        'coverage':{'subject_limit_reached':subject_limited,'assignment_records':len(rows),'assignments_included':len(selected),'assignment_limit_reached':limited or len(rows)>30,'posts_included':min(len(posts),40),'post_limit_reached':len(own_posts)>20 or len(teacher_posts)>20,'attachments_read':0,'attachment_notes':[]}}
    scope={'subject_ids':used,'assignment_ids':assign_refs,'submission_ids':submission_refs,'post_ids':post_refs}
    return context,scope,attachments


def scope_is_current(db,user_id,scope):
    if scope is None:return False
    current=set(db.scalars(member_subject_ids(user_id)))
    if not set(scope.get('subject_ids',[]))<=current:return False
    for model,ids in ((Assignment,scope.get('assignment_ids',[])),(Post,scope.get('post_ids',[]))):
        if ids:
            visible=set(db.scalars(select(model.id).join(Channel,Channel.id==model.channel_id).where(model.id.in_(ids),model.deleted_at.is_(None),Channel.deleted_at.is_(None),Channel.id.in_(visible_channel_ids(user_id)),Channel.subject_id.in_(current))))
            if set(ids)!=visible:return False
    ids=scope.get('submission_ids',[])
    if ids and set(db.scalars(select(Submission.id).where(Submission.id.in_(ids),Submission.student_id==user_id)))!=set(ids):return False
    return True
