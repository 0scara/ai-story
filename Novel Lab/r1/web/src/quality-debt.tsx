import {useState} from 'react'
import type {FormEvent} from 'react'
import {Link} from 'react-router-dom'
import {api,time,useLoad} from './api'
import type {Audit,Chapter} from './api'

const states=['待处理','处理中','已修复','已接受','已撤销'] as const
type State=typeof states[number]
type Event={revision:number;state:State;note:string;version_id:string;created:string}
type Debt=Event&{id:string;issue:string;evidence:string;severity:string;chapter_id:string;chapter_title:string;
  due_title:string;due_reached:number;needs_recheck:number;history:Event[]}
const isOpen=(state:State)=>state==='待处理'||state==='处理中'

export function DeferAuditIssues({project,chapter,audit}:{project:string;chapter:string;audit:{job_id:string;content:Audit}}){
  const chapters=useLoad<Chapter[]>(`/projects/${project}/chapters`)
  const debts=useLoad<Debt[]>(`/projects/${project}/quality-debt`)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const position=chapters.data?.find(row=>row.id===chapter)?.position
  const choices=audit.content.issues.map((issue,index)=>({...issue,index})).filter(issue=>issue.severity!=='阻断')
  if(!choices.length)return null
  async function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const form=event.currentTarget
    const data=new FormData(form)
    setBusy(true);setError('')
    try{
      await api(`/chapters/${chapter}/quality-debt`,{audit_id:audit.job_id,issue_index:Number(data.get('issue')),
        due_chapter_id:data.get('due'),note:data.get('note')})
      form.reset();debts.refresh()
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  return <details className="task-section">
    <summary>将非阻断问题登记为质量债务</summary>
    <form className="form compose" onSubmit={event=>void save(event)}>
      <label>审稿问题<select name="issue" required><option value="">请选择</option>
        {choices.map(item=><option key={item.index} value={item.index}>{item.issue}</option>)}</select></label>
      <label>最晚复核章节<select name="due" required><option value="">请选择</option>
        {chapters.data?.filter(row=>position!==undefined&&row.position>=position).map(row=>
          <option key={row.id} value={row.id}>{row.position} · {row.title}</option>)}</select></label>
      <label>延期理由<textarea name="note" required maxLength={600}/></label>
      <button disabled={busy}>登记质量债务</button>
      {(error||chapters.error||debts.error)&&<p role="alert">{error||chapters.error||debts.error}</p>}
    </form>
    <Link className="text-link" to={`/works/${project}/facts#quality-debt`}>查看作品质量债务</Link>
    {debts.data?.filter(item=>item.chapter_id===chapter).map(item=><p key={item.id}>{item.issue} · {item.state}</p>)}
  </details>
}

export function QualityDebtBoard({project,onChanged}:{project:string;onChanged:()=>void}){
  const path=`/projects/${project}/quality-debt`
  const data=useLoad<Debt[]>(path)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState<string|null>(null)
  const [includeClosed,setIncludeClosed]=useState(false)
  async function save(event:FormEvent<HTMLFormElement>,item:Debt){
    event.preventDefault()
    const form=event.currentTarget
    const values=new FormData(form)
    setBusy(item.id);setError('')
    try{
      await api(path+'/'+item.id,{base:item.revision,state:values.get('state'),note:values.get('note')},'PUT')
      form.reset();data.refresh();onChanged()
    }catch(err){setError((err as Error).message)}finally{setBusy(null)}
  }
  return <section id="quality-debt" className="panel task-section"><h2>质量债务</h2>
    {(error||data.error)&&<p role="alert">{error||data.error}</p>}
    {data.data&&<p>{data.data.filter(item=>isOpen(item.state)).length} 项未关闭 · 未关闭条目随成品包导出。</p>}
    {!!data.data?.some(item=>!isOpen(item.state))&&<label>
      <input type="checkbox" checked={includeClosed} onChange={event=>setIncludeClosed(event.target.checked)}/> 显示已关闭条目
    </label>}
    {data.data?.filter(item=>includeClosed||isOpen(item.state)).map(item=><article key={item.id} className="task-section">
      <h3>{item.issue}</h3>
      <p>{item.severity} · {item.state} · 最晚复核于「{item.due_title}」{item.due_reached&&isOpen(item.state)?'（已到复核节点）':''}</p>
      <Link className="text-link" to={`/works/${project}/${item.chapter_id}/review`}>{item.chapter_title}</Link>
      <p>审稿原文「{item.evidence}」</p>
      {!!item.needs_recheck&&<p>工作稿或正式稿仍出现原证据，请重新复核。</p>}
      <details><summary>处理与历史记录</summary>
        <form className="form" onSubmit={event=>void save(event,item)} key={item.revision}>
          <label>处理状态<select name="state" defaultValue={item.state}>{states.map(state=><option key={state}>{state}</option>)}</select></label>
          <label>处理记录<textarea name="note" required maxLength={600}/></label>
          <button disabled={busy!==null}>保存处理记录</button>
        </form>
        {item.history.map(entry=><p key={entry.revision}>{time(entry.created)} · {entry.state} · {entry.note} · 正文 {entry.version_id.slice(0,8)}</p>)}
      </details>
    </article>)}
  </section>
}
