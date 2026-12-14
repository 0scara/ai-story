import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, time, useLoad } from './api'
import type { Audit, ModelResult, Profile, Release, TaskState } from './api'
import { PromotionPreview } from './promotion'
import type { PromotionDraft, PromotionInput } from './promotion'
import { Status } from './app'
import { GoalApproval, GoalIntakeForm } from './goal-intake'
import type { GoalDraft } from './goal-intake'
import { ContractForm } from './contract-form'
import type { Contract } from './contract-form'

export type CreativeRow={id:string;title:string;kind:'ideas'|'outline'|'draft'|'package'|'audit';state:TaskState;updated:string;task_schema?:string}
type Idea={title:string;hook:string;protagonist:string;conflict:string;ending:string;rationale:string;evidence_ranks:number[]}
type Outline={title:string;premise:string;chapters:{title:string;goal:string;setting:string;pov:string;ending:string}[]}
type Job=CreativeRow&{
  project_id:string|null;chapter_id:string|null;attempts:number;error:string|null
  snapshot:{data:{chapter_contract?:{body:string;sampled:boolean;signature:{contract_revision:number;previous:{status:string;title:string}|null}};
    goal_intake?:{description:string};confirmed_goal?:{mode:string};promotion?:PromotionInput;evidence?:{rank:number;title:string;url:string}[];target?:number;chapters?:number;goal?:string;sandbox?:{formal_chapters:number;recognized_facts:number;facts:unknown[]};rolling?:{formal_chapters:number;recognized_facts:number;facts:unknown[]}};
    model:Profile;messages:{role:string;content:string}[]}
  output:{data:{candidates?:Idea[];body?:string;goal_preview?:GoalDraft;contract_preview?:Contract}&Partial<Outline & Release & Audit & PromotionDraft>;model_result:ModelResult}|null
  progress?:{planned:number;completed:number;characters:number;preview:string}
  accepted:{idea_job?:string;project?:string;outline_job?:string;version?:string;candidate?:number}|null
}
const labels:Record<TaskState,string>={plan:'计划待确认',queued:'排队中',running:'运行中',pausing:'正在暂停',paused:'已暂停',
  review:'结果待审批',done:'已完成',failed:'执行失败',cancelled:'已取消'}
const kind={ideas:'创意候选',outline:'章纲与自动建章',draft:'章节初稿',package:'成品资料',audit:'章节 AI 审稿'}

export function IdeaWorkbench(){
  const [query]=useSearchParams()
  const source=query.get('source'),snapshot=query.get('snapshot')
  const jobs=useLoad<CreativeRow[]>('/creative')
  const [creating,setCreating]=useState(!!source&&!!snapshot)
  const [intake,setIntake]=useState(false)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const navigate=useNavigate()
  async function create(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    const fields={
      title:data.get('title'),goal:data.get('goal'),genre:data.get('genre'),
      target:Number(data.get('target')),chapters:Number(data.get('chapters')),
      source_id:source&&snapshot?source:null,snapshot_id:source&&snapshot?snapshot:null,
    }
    const fingerprint=JSON.stringify(fields)
    const storageKey='novel-idea-plan'
    let request=crypto.randomUUID()
    try{
      const last=JSON.parse(sessionStorage.getItem(storageKey)??'null')
      if(last?.fingerprint===fingerprint)request=last.request
      sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,request}))
    }catch{/* Continue with an in-memory request key. */}
    setBusy(true);setError('')
    try{
      const plan=await api<{id:string}>('/creative/ideas',{...fields,request_key:request})
      try{sessionStorage.removeItem(storageKey)}catch{/* Storage may be disabled. */}
      navigate('/tasks/creative/'+plan.id)
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  return <main className="page"><header className="page-title">
    <div><h1>创意工坊</h1><Link className="text-link" to="/discover">返回市场快照</Link></div>
    <div className="actions"><button onClick={()=>{setIntake(!intake);setCreating(false)}}>解析创作目标</button>
      <button className="primary" onClick={()=>{setCreating(!creating);setIntake(false)}}>新建创意任务</button></div>
  </header>
  {intake&&<GoalIntakeForm source={source} snapshot={snapshot}/>}
  {creating&&<form className="form compose" onSubmit={e=>void create(e)}>
    {source&&snapshot?<p>此计划引用所选榜单快照，允许生成结果引用其中实际存在的排名。</p>:
      <p>从离线原创目标生成三套候选。</p>}
    <label>任务名称<input name="title" required maxLength={100}/></label>
    <label>创作目标<textarea name="goal" required rows={3} maxLength={1500}/></label>
    <label>题材<input name="genre" required maxLength={80}/></label>
    <div className="field-grid">
      <label>全篇目标字符数<input name="target" type="number" required min={500} max={30000} defaultValue={20000}/></label>
      <label>预计章节数<input name="chapters" type="number" required min={1} max={15} defaultValue={10}/></label>
    </div>
    <button className="primary" disabled={busy}>预览执行计划</button>
    {error&&<Status error={error}/>}
  </form>}
  {jobs.error&&<Status error={jobs.error}/>}
  <CreativeList list={jobs.data}/></main>
}

export function CreativeList({list}:{list:CreativeRow[]|undefined}){
  return <div className="item-list">{list?.map(job=><Link className="item" key={job.id} to={'/tasks/creative/'+job.id}>
    <strong>{job.title}</strong><small>{job.task_schema==='chapter_contract/1'?'章节合同':job.task_schema==='goal_intake/1'?'目标解析':job.task_schema==='promotion/1'?'发布运营':kind[job.kind]} · {labels[job.state]} · {time(job.updated)}</small></Link>)}</div>
}

export function CreativeJob(){
  const {jobId=''}=useParams()
  const state=useLoad<Job>('/creative/'+jobId)
  return <main className="page"><header className="page-title"><div><h1>创作任务</h1>
    <div className="actions"><Link className="text-link" to="/tasks">全部任务</Link>
      <Link className="text-link" to="/discover/ideas">创意工坊</Link></div></div></header>
    {state.data?<CreativeResult key={jobId} job={state.data} refresh={state.refresh}/>:<Status error={state.error}/>}
  </main>
}

function CreativeResult({job,refresh}:{job:Job;refresh:()=>void}){
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const navigate=useNavigate()
  useEffect(()=>{
    if(!['queued','running','pausing'].includes(job.state))return
    const timer=setInterval(refresh,1100);return()=>clearInterval(timer)
  },[job.state,refresh])
  async function execute(action:()=>Promise<void>){
    setBusy(true);setError('')
    try{await action();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const act=(action:string)=>void execute(async()=>{await api(`/creative/${job.id}/actions`,{action})})
  const data=job.snapshot.data
  const output=job.output?.data
  const release=job.kind==='package'&&output?.cover_brief?output as Release:null
  const audit=job.kind==='audit'&&output?.issues?output as Audit:null
  return <section className="task-detail">
    <div className="task-heading"><div><h2>{data.chapter_contract?'章节合同草案':data.goal_intake?'目标解析':data.promotion?'发布运营':data.sandbox?'剧情沙盘':data.rolling?'滚动规划':kind[job.kind]} · {job.title}</h2>
      <p>{job.snapshot.model.model} · {job.progress?`已保存 ${job.progress.completed} / ${job.progress.planned} 个计划段 · ${job.progress.characters} 字符`:`已用 ${job.attempts} / 3 次调用`}</p></div><span>{labels[job.state]}</span></div>
    <div className="actions">
      {job.state==='plan'&&<button className="primary" disabled={busy} onClick={()=>act('confirm')}>确认并执行</button>}
      {['queued','running'].includes(job.state)&&<button disabled={busy} onClick={()=>act('pause')}>暂停</button>}
      {job.state==='paused'&&<button disabled={busy} onClick={()=>act('resume')}>恢复</button>}
      {['plan','queued','running','pausing','paused','review'].includes(job.state)&&<button disabled={busy}
        onClick={()=>{if(window.confirm('取消创作任务？已入库的结果仍可查看。'))act('cancel')}}>取消任务</button>}
      {job.accepted?.outline_job&&<Link className="text-link" to={'/tasks/creative/'+job.accepted.outline_job}>查看后续章纲任务</Link>}
      {job.accepted?.project&&<Link className="text-link" to={'/works/'+job.accepted.project+(job.kind==='package'?'/facts':'')}>{data.promotion?'返回发布运营':job.kind==='package'?'查看成品资料':data.rolling?'返回作品':'打开新建作品'}</Link>}
      {job.chapter_id&&<Link className="text-link" to={`/works/${job.project_id}/${job.chapter_id}`}>打开章节正文</Link>}
    </div>
    {error&&<Status error={error}/>}{job.error&&<Status error={job.error}/>}
    {data.rolling&&<p>锁定 {data.rolling.formal_chapters} 个已定稿章节和 {data.rolling.facts.length} / {data.rolling.recognized_facts} 条正式事实。</p>}
    <details className="task-section"><summary>锁定的输入、模型预算和执行范围</summary>
      <p className="muted">本机模型 · 输出上限 {job.snapshot.model.max_output} Token</p>
      {job.snapshot.messages.map(m=><p className="plain" key={m.role}>{m.content}</p>)}
    </details>
    {data.chapter_contract&&<section className="task-section">
      <p>{data.chapter_contract.body.trim()?'从当前正文提取章节合同':'根据前文和作者意图拟定章节计划'}{
        data.chapter_contract.sampled?' · 正文较长，本次读取开头和结尾':''
      }。</p>
      {data.chapter_contract.signature.previous&&<p>参考 {data.chapter_contract.signature.previous.title} · {
        data.chapter_contract.signature.previous.status}</p>}
      {job.state==='review'&&output?.contract_preview&&<ContractForm value={output.contract_preview}
        busy={busy} label="确认并保存章节合同" onSave={content=>void execute(async()=>{
          await api(`/creative/${job.id}/accept-contract`,{base:data.chapter_contract?.signature.contract_revision,...content})
          navigate(`/works/${job.project_id}/${job.chapter_id}/review`)
        })}/>}
      {job.state==='done'&&<Link className="text-link" to={`/works/${job.project_id}/${job.chapter_id}/review`}>返回章节合同</Link>}
    </section>}
    {data.goal_intake&&output?.goal_preview&&['review','done'].includes(job.state)&&
      <GoalApproval job={job.id} draft={output.goal_preview} idea={job.accepted?.idea_job}/>}
    {data.confirmed_goal?.mode==='仅预览候选'&&<p>此任务只预览候选。</p>}
    {output?.candidates?.map((idea,index)=><section className="task-section" key={idea.title}>
      <h3>{idea.title}</h3><p>{idea.hook}</p><p><strong>主角</strong>　{idea.protagonist}</p>
      <p><strong>核心冲突</strong>　{idea.conflict}</p><p><strong>结局方向</strong>　{idea.ending}</p>
      <p>{idea.rationale}</p>
      {idea.evidence_ranks.map(rank=>{const source=data.evidence?.find(e=>e.rank===rank)
        return source?<a key={rank} className="text-link" href={source.url} target="_blank" rel="noopener noreferrer">{source.title} · 第 {rank} 名</a>:null
      })}
      {job.state==='review'&&data.confirmed_goal?.mode!=='仅预览候选'&&<button disabled={busy} onClick={()=>void execute(async()=>{
        const res=await api<{id:string}>(`/creative/${job.id}/choose`,{candidate:index+1})
        navigate('/tasks/creative/'+res.id)
      })}>{data.sandbox?'选择此分支并预览后续章纲':'选择此创意并预览章纲计划'}</button>}
    </section>)}
    {!!output?.chapters&&<section className="task-section"><h3>{output.title} · {output.chapters.length} 章</h3>
      <p className="plain">{output.premise}</p>{output.chapters.map((chapter,index)=><details key={chapter.title}>
        <summary>第 {index+1} 章 · {chapter.title}</summary><p>{chapter.goal}</p><p className="muted">{chapter.pov} · {chapter.setting}</p>
      </details>)}
      {job.state==='review'&&<button className="primary" disabled={busy} onClick={()=>void execute(async()=>{
        const res=await api<{project:string}>(`/creative/${job.id}/apply`,{})
        navigate('/works/'+res.project)
      })}>{data.rolling?'确认并追加到现有目录':'确认章纲并自动建章'}</button>}</section>}
    {job.progress?.preview&&!output?.body&&<section className="task-section"><h3>已保存的分段正文</h3>
      <p className="plain">{job.progress.preview}</p>
    </section>}
    {output?.body&&<section className="task-section"><h3>章节初稿候选</h3>
      {data.target&&<p>目标 {data.target} 字符 · 草稿 {[...output.body].filter(char=>!/\s/u.test(char)).length} 个非空白字符</p>}
      <p className="plain">{output.body}</p>
      {job.state==='review'&&<button className="primary" disabled={busy} onClick={()=>{
        if(window.confirm('采纳为新的章节工作稿？原正文版本仍可恢复。'))void execute(async()=>{
          await api(`/creative/${job.id}/apply`,{});navigate(`/works/${job.project_id}/${job.chapter_id}`)
        })
      }}>采纳为工作稿</button>}
    </section>}
    {audit&&<section className="task-section"><h3>审稿结果</h3>
      <AuditPreview audit={audit}/>
      {job.chapter_id&&<Link className="text-link" to={`/works/${job.project_id}/${job.chapter_id}/review`}>打开审稿与事实确认</Link>}
    </section>}
    {data.promotion&&<><PromotionPreview input={data.promotion} draft={output?.schedule?output as PromotionDraft:undefined}/>
      {job.state==='review'&&<button className="primary" disabled={busy} onClick={()=>void execute(async()=>{
        await api(`/creative/${job.id}/apply`,{})
      })}>确认并保存运营方案</button>}</>}
    {release&&<section className="task-section"><h3>成品资料候选</h3>
      <ReleasePreview release={release}/>
      {job.state==='review'&&<button className="primary" disabled={busy} onClick={()=>void execute(async()=>{
        await api(`/creative/${job.id}/apply`,{});navigate(`/works/${job.project_id}/facts`)
      })}>确认并保存成品资料</button>}
    </section>}
    {!!job.output?.model_result.trimmed_segments&&<p className="muted">
      {job.output.model_result.trimmed_segments} 个中间分段按完整句限制长度，后段接续已保存正文。
    </p>}
    {job.output&&<p className="muted">真实用时 {job.output.model_result.elapsed_ms} 毫秒 · 输出 {job.output.model_result.output_tokens??'未知'} Token</p>}
  </section>
}

export function ReleasePreview({release}:{release:Release}){
  return <div className="form">
    <h3>{release.title}</h3><p>{release.summary}</p><p className="plain">{release.description}</p>
    <p>标签　{release.tags.join('、')}</p><p>{release.recommendation}</p>
    <details><summary>封面设计说明</summary><p className="plain">{release.cover_brief}</p></details>
  </div>
}

export function AuditPreview({audit,onRepair,disabled}:{audit:Audit;onRepair?:(index:number)=>void;disabled?:boolean}){
  return <div className="form"><p>{audit.summary}</p>
    {audit.issues.map((issue,index)=><article key={index} className="history-row">
      <h3>{issue.severity} · {issue.issue}</h3><p className="plain">证据　{issue.evidence}</p><p>{issue.fix}</p>
      {onRepair&&issue.severity!=='建议'&&<button className="ai" disabled={disabled} onClick={()=>onRepair(index)}>预览定向修订</button>}
    </article>)}
    {audit.facts.length>0&&<details><summary>{audit.facts.length} 条待确认事实</summary>
      {audit.facts.map(f=><p key={f.key}>{f.key} · {f.value} · {f.evidence}</p>)}</details>}
  </div>
}
