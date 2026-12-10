"use strict";

(() => {
  const entrance=document.querySelector("#open-learning-feedback");
  if (!entrance) return;
  let active=false,generation=0,timer=null,busy=false,historyCursor=null,selected=null;
  const records=new Map();
  let renderedKey="",reloadPending=false;
  let list,detail,error,status,generate,more;
  const labels={queued:"作成待ち",running:"作成中",completed:"作成済み",failed:"作成失敗",legacy:"以前の記録"};
  function leave(){active=false;generation++;if(timer!==null)window.clearTimeout(timer);timer=null;entrance.setAttribute("aria-pressed","false");}
  function stop(){leave();selected=null;historyCursor=null;busy=false;records.clear();renderedKey="";reloadPending=false;}
  function show(job){
    selected=job.id;const key=JSON.stringify(job);if(key===renderedKey)return;renderedKey=key;detail.replaceChildren();
    detail.append(node("h3","",displayDate(job.created_at)+" のフィードバック"));
    if(job.status==='queued'||job.status==='running'){detail.append(node("p","muted","学習記録を確認してフィードバックを作成しています。この画面を閉じても処理は続きます。"));return;}
    if(job.status==='failed'){detail.append(node("p","form-error",job.error_message||"作成できませんでした。もう一度作成してください。"));return;}
    if(!job.available){detail.append(node("p","muted","対象の所属や学習記録が変更されたため、この結果は表示できません。新しく作成してください。"));return;}
    if(!job.report){detail.append(node("p","muted","この記録は現在の表示形式に対応していません。"));return;}
    const report=job.report,feedback=report.feedback;
    detail.append(node("p","muted","対象期間: "+displayDate(report.period_start)+" 〜 "+displayDate(report.period_end)+"（以前の未提出課題も含む）"),node("p","learning-summary preserve-lines",feedback.summary));
    const references=new Map(report.evidence.map(item=>[item.id,item]));
    function points(title,items){
      const section=node("section","learning-points");section.append(node("h4","",title));
      if(!items.length)section.append(node("p","muted","判断できる記録がまだ十分ではありません。"));
      items.forEach(point=>{
        const article=node("article","learning-point");article.append(node("strong","",point.title),node("p","preserve-lines",point.detail));
        if(point.evidence_ids.length)article.append(node("small","muted","根拠: "+point.evidence_ids.map(id=>references.get(id)?.title||id).join(" / ")));
        section.append(article);
      });detail.append(section);
    }
    points("得意なところ",feedback.strengths);points("改善したいところ",feedback.improvements);
    const actions=node("section","learning-actions");actions.append(node("h4","","次に取り組むこと"));const actionList=node("ol","");feedback.next_actions.forEach(text=>actionList.append(node("li","preserve-lines",text)));actions.append(actionList);detail.append(actions);
    const metrics=node("section","learning-metrics");metrics.append(node("h4","","提出状況と比較"));
    report.metrics.forEach(metric=>{
      const card=node("article","learning-metric");card.append(node("strong","",metric.subject_name||"教科"),node("p","","提出 "+metric.submitted+" / "+metric.assignments+"件、締切後提出 "+metric.late_submissions+"件"));
      card.append(node("p","",metric.due_completion_rate==null?"締切済みの課題はありません。":"締切済み課題の提出率: "+metric.due_completion_rate+"%"));
      card.append(node("p","muted",metric.peer_completion_rate==null?"比較に十分な人数・課題がないため、他の生徒との比較は表示していません。":"同じ教科の比較対象 "+metric.comparison_students+"人の提出率: "+metric.peer_completion_rate+"%"));
      if(metric.average_released_score_rate!=null)card.append(node("p","","返却済み "+metric.graded_assignments+"課題の平均得点率: "+metric.average_released_score_rate+"%"));
      metrics.append(card);
    });detail.append(metrics);
    const coverage=report.coverage;
    detail.append(node("p","muted learning-coverage","分析に使った記録: 課題 "+coverage.assignments_included+"件 / チャット "+coverage.posts_included+"件 / 添付本文 "+(coverage.attachments_included??coverage.attachments_read)+"件"));
    if(coverage.assignment_limit_reached||coverage.post_limit_reached||coverage.subject_limit_reached||coverage.context_truncated)detail.append(node("p","muted","記録が多いため、一部を選んで分析しています。"));
    const notes=[...feedback.limitations,...(coverage.attachment_notes||[]).filter(item=>item.status!=='一部抜粋').map(item=>item.filename+": "+item.status)];
    if(notes.length){const limits=node("details","learning-limitations");limits.append(node("summary","","分析に含められなかった内容・補足"));notes.forEach(text=>limits.append(node("p","muted",text)));detail.append(limits);}
    detail.append(node("p","muted","AIによる助言です。提出率だけで理解度や能力を決めるものではありません。内容を確認し、学習の参考にしてください。"));
  }
  function renderJobs(items,append=false){
    items.forEach(job=>records.set(job.id,job));
    if(!append)list.replaceChildren();
    items.forEach(job=>{
      const button=node("button","learning-history-item");button.type="button";button.dataset.learningJobId=String(job.id);
      button.append(node("strong","",displayDate(job.created_at)),node("span","badge",labels[job.status]||job.status),node("small","muted",job.trigger==='weekly'?"週次のフィードバック":"手動で作成"));
      button.addEventListener("click",()=>{show(job);list.querySelectorAll("button").forEach(item=>item.classList.toggle("active",item===button));});list.append(button);
    });
    if(!list.children.length)list.append(node("p","muted","まだフィードバックがありません。「フィードバックを作成」から作成できます。"));
    const chosen=records.get(selected)||(!append?items[0]:null);
    if(chosen)show(chosen);else if(!append)detail.replaceChildren(node("p","muted","作成したフィードバックをここに表示します。"));
  }
  async function load(append=false){
    if(!active||document.hidden)return;if(busy){if(!append)reloadPending=true;return;}if(timer!==null)window.clearTimeout(timer);timer=null;busy=true;generate.disabled=true;more.disabled=true;error.textContent="";
    const gen=generation,token=state.token;
    try{
      const [config,page]=await Promise.all([api('/me/learning-feedback/config'),api('/me/learning-feedback'+(append&&historyCursor?'?before_id='+historyCursor:''))]);
      if(!active||gen!==generation||token!==state.token)return;
      page.items.forEach(job=>records.set(job.id,job));
      const pending=[...records.values()].some(job=>['queued','running'].includes(job.status));
      generate.disabled=!config.enabled||pending;
      status.textContent=!config.enabled?"AIフィードバックは現在準備中です。":pending?"フィードバックを作成しています…":config.weekly_enabled?"週1回（"+['月','火','水','木','金','土','日'][config.weekly_day]+"曜 "+config.weekly_hour+"時・日本時間）に作成します。手動でも作成できます。":"フィードバックを手動で作成できます。";
      renderJobs(page.items,append);historyCursor=page.next_before_id;more.hidden=!historyCursor;
      if(pending){if(timer!==null)window.clearTimeout(timer);timer=window.setTimeout(()=>{timer=null;load();},5000);}
    }catch(failure){if(active&&gen===generation){error.textContent=failure.message;generate.disabled=false;}}
    finally{if(active&&gen===generation){busy=false;more.disabled=false;if(reloadPending){reloadPending=false;load();}}}
  }
  async function open(){
    if(!state.user||state.user.user_type!=='student')return;
    window.supportterMobile?.showContent("feedback");
    leave();active=true;busy=false;selected=null;historyCursor=null;records.clear();renderedKey="";reloadPending=false;++state.viewVersion;
    window.supportterLearningProgress?.leave();
    window.supportterLivePosts?.stop();window.supportterSearch?.leave();window.supportterMyAssignments?.leave();window.supportterPostFiles?.resetComposer(null);window.supportterImages?.clear();
    state.channel=null;clearDetail();notice("");entrance.setAttribute("aria-pressed","true");
    document.querySelector('#post-form').hidden=true;document.querySelector('#new-assignment').hidden=true;document.querySelector('#search-this-channel').hidden=true;
    document.querySelector('#subject-name').textContent="学習状況";document.querySelector('#channel-name').textContent="AIフィードバック";
    document.querySelectorAll('.channel-button').forEach(item=>{item.classList.remove('active');item.setAttribute('aria-current','false');});
    const panel=node('section','learning-feedback');generate=node('button','primary compact','フィードバックを作成');generate.type='button';
    status=node('p','muted learning-status','設定と履歴を読み込んでいます…');status.setAttribute('role','status');error=node('p','form-error');error.setAttribute('role','alert');
    list=node('div','learning-history');detail=node('div','learning-report');more=node('button','quiet-button','以前の記録を表示');more.type='button';more.hidden=true;
    const progressLink=node('button','quiet-button learning-progress-link','学習状況を確認');progressLink.type='button';progressLink.addEventListener('click',()=>window.supportterLearningProgress?.open());
    panel.append(generate,progressLink,status,error,list,more,detail);mainContent.replaceChildren(panel);
    generate.addEventListener('click',async()=>{
      if(generate.disabled||busy)return;const gen=generation;generate.disabled=true;error.textContent='';
      try{const job=await api('/me/learning-feedback',{method:'POST'});if(active&&generation===gen){selected=job.id;await load();}}
      catch(failure){if(active&&generation===gen){error.textContent=failure.message;generate.disabled=false;}}
    });more.addEventListener('click',()=>load(true));await load();
  }
  entrance.addEventListener('click',open);
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&timer!==null){window.clearTimeout(timer);timer=null;}else if(active&&!document.hidden)load();});
  window.supportterLearningFeedback={open,leave,stop,refresh:()=>load(),isActive:()=>active};
})();
