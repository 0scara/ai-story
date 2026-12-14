import { Retrospective } from './retrospective'
import { BookReview } from './book-review'
import { DeferAuditIssues, QualityDebtBoard } from './quality-debt'
import { StoryKnowledge } from './story-knowledge'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, download, time, useLoad } from './api'
import { Status } from './app'
import { AuditPreview, ReleasePreview } from './creative'
import { PromotionPlans } from './promotion'
import { Covers } from './covers'
import type { Audit, Release } from './api'

import { ContractForm, requirements } from './contract-form'
import type { Contract } from './contract-form'

type Fact={fact_key:string;value:string;evidence:string}
type Publication={
  has_unreviewed_predecessors:boolean;has_body:boolean;planned_characters:number|null;audit:{job_id:string;content:Audit}|null
  contract:{revision:number;content:Contract}|null;head:string;issues:string[];facts:Fact[]
  official:{id:string;needs_review:number;version_id:string;review:string}|null
  history:{id:string;version_id:string;contract_revision:number;created:string}[]
}
export function ChapterPublication({id,project}:{id:string;project:string}){
  const navigate=useNavigate()
  const state=useLoad<Publication>(`/chapters/${id}/publication`)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [editing,setEditing]=useState(false)
  const [hint,setHint]=useState('')
  const modelKey='novel-chapter-model-'+project
  const [model,setModel]=useState(()=>sessionStorage.getItem(modelKey)??'')
  const [discovering,setDiscovering]=useState(false)
  const [models,setModels]=useState<{id:string}[]>([])
  async function discoverModels(){
    setDiscovering(true);setError('')
    try{
      const found=await api<{models:{id:string}[]}>('/models/discover?provider=ollama&url=http%3A%2F%2F127.0.0.1%3A11434')
      setModels(found.models.filter(item=>!item.id.includes('embedding')))
    }catch(err){setError((err as Error).message)}finally{setDiscovering(false)}
  }
  if(!state.data)return <main className="page"><Status error={state.error}/></main>
  const item=state.data
  const contract=item.contract
  async function apply(action:()=>Promise<void>){
    setBusy(true);setError('')
    try{await action();state.refresh()}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <main className="page detail">
    <header className="page-title"><div><h1>章节审稿与定稿</h1>
      <Link className="text-link" to={`/works/${project}/${id}`}>返回章节正文</Link></div>
      <div className="actions">
        <button className="ai" disabled={busy} onClick={()=>void apply(async()=>{
          const plan=await api<{id:string}>(`/creative/chapters/${id}/contract-plan`,
            {request_key:crypto.randomUUID(),hint,local_model:model||null})
          navigate('/tasks/creative/'+plan.id)
        })}>{item.has_body?'AI 从正文提取合同':'AI 拟定本章计划'}</button>
        <button onClick={()=>setEditing(!editing)}>{editing?'关闭合同编辑':contract?'编辑合同':'建立合同'}</button>
      </div>
    </header>
    <div className="actions task-section">
      <button onClick={()=>void discoverModels()} disabled={discovering||busy}>查找可用的本机模型</button>
      {!!models.length&&<label>临时模型<select value={model} onChange={e=>{
        setModel(e.target.value)
        sessionStorage.setItem(modelKey,e.target.value)
      }}>
        <option value="">使用作品配置</option>{models.map(item=><option key={item.id}>{item.id}</option>)}
      </select></label>}
      {!!model&&<small>合同和初稿临时使用 {model}</small>}
    </div>
    {!item.has_body&&<label>想让本章发生什么（选填）
      <input value={hint} onChange={e=>setHint(e.target.value)} maxLength={500}/>
    </label>}
    {editing&&<ContractForm key={contract?.revision??0} value={contract?.content} busy={busy} label="保存合同版本"
      onSave={content=>void apply(async()=>{
        await api(`/chapters/${id}/contract`,{base:contract?.revision??0,...content},'PUT')
        setEditing(false)
      })}/>}
    {contract&&!editing&&<details className="panel"><summary>创作合同 V{contract.revision}</summary>
      {requirements.map(([key,label])=>contract.content[key]&&<p key={key}><strong>{label}</strong>　{contract.content[key]}</p>)}</details>}
    {error&&<Status error={error}/>}
    {contract&&<section className="panel"><h2>生成章节初稿</h2>
      <form className="form task-section" onSubmit={e=>{
        e.preventDefault()
        const fields=new FormData(e.currentTarget)
        const target=Number(fields.get('target'))
        const use_working_context=fields.get('use_working_context')==='on'
        void apply(async()=>{
          const plan=await api<{id:string}>(`/creative/chapters/${id}/draft`,{target,request_key:crypto.randomUUID(),local_model:model||null,use_working_context})
          navigate('/tasks/creative/'+plan.id)
        })
      }}><label>目标字符数<input type="number" name="target" min={80} max={2500} defaultValue={item.planned_characters??1500} required/></label>
      {item.has_unreviewed_predecessors&&<label><input type="checkbox" name="use_working_context"/>
        从前文工作稿试写（采纳后保存为当前章工作稿）</label>}
      <button className="ai" disabled={busy}>预览初稿计划</button></form>
    </section>}
    <section className="panel task-section"><div className="section-heading"><h2>AI 审稿与事实建议</h2>
      <button className="ai" disabled={busy||!contract} onClick={()=>void apply(async()=>{
        const plan=await api<{id:string}>(`/creative/chapters/${id}/audit`,{request_key:crypto.randomUUID()})
        navigate('/tasks/creative/'+plan.id)
      })}>预览审稿计划</button></div>
      {item.audit?<AuditPreview audit={item.audit.content} onRepair={index=>void apply(async()=>{
        const plan=await api<{id:string}>(`/chapters/${id}/audit-repair`,
          {audit_id:item.audit?.job_id,issue_index:index,request_key:crypto.randomUUID()})
        navigate('/tasks/'+plan.id)
      })} disabled={busy}/>:<p className="muted">当前正文版本尚无 AI 审稿记录。</p>}
    </section>
    {item.audit&&<DeferAuditIssues key={item.audit.job_id} project={project} chapter={id} audit={item.audit}/>}
    <section className="panel"><h2>定稿检查</h2>
      {item.issues.length?<ul>{item.issues.map(issue=><li key={issue}>{issue}</li>)}</ul>:
        <p>当前正文通过空文、重复内容和合同文字检查。叙事逻辑、人物状态及事实仍须人工复核。</p>}
      <p className="muted">{item.official?item.official.needs_review?'正式稿待复核':
        item.head===item.official.version_id?'当前版本已定稿':'有新工作稿，仍使用上次确认的正式稿':'尚无正式稿'}</p>
      {contract&&!item.issues.length&&(!item.official||item.official.needs_review||item.official.version_id!==item.head)&&
        <CommitForm key={item.head+':'+contract.revision+':'+(item.audit?.job_id??'')} id={id} item={item} busy={busy} apply={apply}/>}
    </section>
    {!!item.history.length&&<section className="panel"><h2>定稿记录</h2>{item.history.map(row=><p key={row.id}>
      {time(row.created)} · 合同 V{row.contract_revision} · <small>正文 {row.version_id.slice(0,8)}</small></p>)}</section>}
  </main>
}

type EditableFact={key:string;value:string;evidence:string;replaces:string}
function CommitForm({id,item,busy,apply}:{id:string;item:Publication;busy:boolean;apply:(action:()=>Promise<void>)=>Promise<void>}){
  const [facts,setFacts]=useState<EditableFact[]>(()=>item.facts.map(f=>({key:f.fact_key,value:f.value,evidence:f.evidence,replaces:''})))
  function loadSuggestedFacts(){
    setFacts(rows=>{
      const known=new Set(rows.map(row=>row.key))
      return [...rows,...(item.audit?.content.facts??[]).filter(f=>!known.has(f.key)).map(f=>({...f,replaces:f.replaces??''}))].slice(0,50)
    })
  }
  const amend=(index:number,key:keyof EditableFact,value:string)=>setFacts(rows=>rows.map((f,i)=>i===index?{...f,[key]:value}:f))
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(!window.confirm('将此工作稿确认为正式正文，并同时提交核对过的事实？'))return
    const data=new FormData(e.currentTarget)
    const payload={base:item.head,contract_revision:item.contract?.revision,review:data.get('review'),
      facts:facts.map(f=>({...f,replaces:f.replaces.trim()||null}))}
    const storageKey='novel-formal-'+id
    const fingerprint=JSON.stringify(payload)
    let key=crypto.randomUUID()
    try{
      const old=JSON.parse(sessionStorage.getItem(storageKey)??'null')
      if(old?.fingerprint===fingerprint)key=old.key
      sessionStorage.setItem(storageKey,JSON.stringify({key,fingerprint}))
    }catch{/* Continue with an in-memory key. */}
    await apply(async()=>{
      await api(`/chapters/${id}/publication`,{...payload,request_key:key})
      try{sessionStorage.removeItem(storageKey)}catch{/* Storage may be disabled. */}
    })
  }
  return <form className="form task-section" onSubmit={e=>void submit(e)}>
    <label>人工审稿记录<textarea name="review" required rows={3} maxLength={2000}/></label>
    <h3>随正文提交的事实</h3>
    {!!item.audit?.content.facts.length&&<button type="button" onClick={loadSuggestedFacts}>载入 AI 事实建议</button>}
    {facts.map((f,i)=><fieldset className="form" key={i}>
      <legend>事实 {i+1}</legend>
      <label>名称<input required value={f.key} maxLength={160} onChange={e=>amend(i,'key',e.target.value)}/></label>
      <label>当前值<input required value={f.value} maxLength={600} onChange={e=>amend(i,'value',e.target.value)}/></label>
      <label>正文原文证据<textarea required rows={2} value={f.evidence} maxLength={600} onChange={e=>amend(i,'evidence',e.target.value)}/></label>
      <label>被替换的旧值（状态变化时填写）<input value={f.replaces} maxLength={600} onChange={e=>amend(i,'replaces',e.target.value)}/></label>
      <button type="button" onClick={()=>setFacts(rows=>rows.filter((_,j)=>i!==j))}>移除此事实</button>
    </fieldset>)}
    <div className="actions"><button type="button" disabled={facts.length>=50}
      onClick={()=>setFacts(rows=>[...rows,{key:'',value:'',evidence:'',replaces:''}])}>增加事实</button>
      <button className="primary" disabled={busy}>定稿并提交事实</button></div>
  </form>
}

export function ProjectPublication({project}:{project:string}){
  const navigate=useNavigate()
  const [reviewRevision,setReviewRevision]=useState(0)
  const release=useLoad<{latest:{revision:number;content:Release}|null;current:boolean}>(`/projects/${project}/release`)
  const facts=useLoad<(Fact&{chapter_id:string;chapter_title:string;version_id:string})[]>(`/projects/${project}/facts`)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function exportAs(format:string){
    setBusy(true);setError('')
    try{await download(format==='zip'?`/projects/${project}/release.zip`:`/projects/${project}/export/${format}`,'Novel Lab.'+format)}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function prepareRelease(){
    setBusy(true);setError('')
    try {
      const plan=await api<{id:string}>(`/creative/projects/${project}/package`,{request_key:crypto.randomUUID()})
      navigate('/tasks/creative/'+plan.id)
    } catch(e) {setError((e as Error).message)}
    finally {setBusy(false)}
  }
  return <main className="page detail">
    <header className="page-title"><div><h1>事实与成品</h1><p>按章节顺序导出正式正文。</p></div></header>
    <section className="panel"><h2>导出正文</h2><div className="actions task-section">
      {['txt','md','docx','epub'].map(format=><button key={format} disabled={busy} onClick={()=>void exportAs(format)}>导出 {format.toUpperCase()}</button>)}</div>
      {error&&<Status error={error}/>}
    </section>
    <section className="panel task-section"><h2>成品包</h2>
      <div className="actions"><button className="ai" disabled={busy} onClick={()=>void prepareRelease()}>预览成品资料生成计划</button>
        {release.data?.current&&<button className="primary" disabled={busy} onClick={()=>void exportAs('zip')}>下载成品 ZIP</button>}</div>
      {release.error&&<Status error={release.error}/>}
      {release.data?.latest&&<><p className="muted">资料 V{release.data.latest.revision} · {release.data.current?'对应当前正式稿':'对应历史正式稿，请重新生成'}</p>
        <ReleasePreview release={release.data.latest.content}/></>}
    </section>
    <Covers project={project}/>
    <PromotionPlans key={project} project={project} available={!!release.data?.current}/>
    <BookReview key={project} project={project} revision={reviewRevision}/>
    <Retrospective key={project} project={project}/>
    <QualityDebtBoard key={project} project={project} onChanged={()=>setReviewRevision(revision=>revision+1)}/>
    <StoryKnowledge key={project} project={project}/>
    <section className="panel"><h2>当前已生效的故事事实</h2>
      {!facts.data?<Status error={facts.error}/>:!facts.data.length?<Status>暂无已生效事实</Status>:facts.data.map(f=>
        <article className="task-section" key={f.fact_key}><h3>{f.fact_key} · {f.value}</h3><p>{f.evidence}</p>
          <Link className="text-link" to={`/works/${project}/${f.chapter_id}/review`}>{f.chapter_title} · 正文 {f.version_id.slice(0,8)}</Link></article>)}
    </section>
  </main>
}
