import {useState} from 'react'
import type {FormEvent} from 'react'
import {Link,useNavigate} from 'react-router-dom'
import {api} from './api'

type Mode='人机协作'|'仅预览候选'
export type GoalDraft={title:string;objective:string;genre:string;platform:string;target:number;chapters:number;
  mode:Mode;constraints:string;external_request:string;requested_mode:string|null;default_fields:string[]}
const labels:Record<string,string>={title:'任务名称',platform:'目标平台',genre:'题材',target:'目标字符数',chapters:'章节数',mode:'执行方式'}

export function GoalIntakeForm({source,snapshot}:{source:string|null;snapshot:string|null}){
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const navigate=useNavigate()
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const description=new FormData(event.currentTarget).get('description')
    setBusy(true);setError('')
    try{
      const job=await api<{id:string}>('/creative/goal-intake',{
        description,source_id:source,snapshot_id:snapshot,request_key:crypto.randomUUID()
      })
      navigate('/tasks/creative/'+job.id)
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  return <form className="form compose" onSubmit={submit}>
    <label>用自己的话描述创作目标<textarea name="description" required minLength={5} maxLength={2200} rows={4}/></label>
    <button disabled={busy}>预览目标解析</button>
    {error&&<p role="alert">{error}</p>}
  </form>
}

export function GoalApproval({job,draft,idea}:{job:string;draft:GoalDraft;idea?:string}){
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const navigate=useNavigate()
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const form=new FormData(event.currentTarget)
    setBusy(true);setError('')
    try{
      const next=await api<{id:string}>(`/creative/${job}/accept-goal`,{
        title:form.get('title'),objective:form.get('objective'),platform:form.get('platform'),genre:form.get('genre'),
        mode:form.get('mode'),constraints:form.get('constraints'),local_only:form.get('local_only')==='on',
        target:Number(form.get('target')),chapters:Number(form.get('chapters'))
      })
      navigate('/tasks/creative/'+next.id)
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  return <section className="task-section"><h3>结构化创作目标</h3>
    {!!draft.default_fields.length&&<p>待作者确认的默认项　{draft.default_fields.map(key=>labels[key]??key).join('、')}</p>}
    {!!draft.requested_mode&&<p>解析出的执行方式为「{draft.requested_mode}」。请选择本机支持的执行方式。</p>}
    {!!draft.external_request&&<p>待授权的外部事项　{draft.external_request}</p>}
    {(draft.target>30000||draft.chapters>15||draft.target<500)&&
      <p>原目标超出当前候选流程的篇幅范围，请先填入本次可执行的部分。</p>}
    {idea?<Link className="text-link" to={'/tasks/creative/'+idea}>查看已建立的创意计划</Link>:
      <form className="form compose" onSubmit={submit}>
        <div className="field-grid">
          <label>任务名称<input name="title" required maxLength={100} defaultValue={draft.title}/></label>
          <label>目标平台<input name="platform" required maxLength={100} defaultValue={draft.platform}/></label>
          <label>题材<input name="genre" required maxLength={80} defaultValue={draft.genre}/></label>
          <label>执行方式<select name="mode" defaultValue={draft.mode}><option>人机协作</option><option>仅预览候选</option></select></label>
          <label>目标字符数<input name="target" type="number" required min={500} max={30000} defaultValue={draft.target}/></label>
          <label>章节数<input name="chapters" type="number" required min={1} max={15} defaultValue={draft.chapters}/></label>
        </div>
        <label>创作目标<textarea name="objective" required maxLength={1400} defaultValue={draft.objective}/></label>
        <label>写作限制<textarea name="constraints" maxLength={800} defaultValue={draft.constraints}/></label>
        <label><input type="checkbox" name="local_only" required/>确认仅创建本机创意候选计划，外部事项另行授权</label>
        <button className="primary" disabled={busy}>确认目标并预览候选计划</button>
        {error&&<p role="alert">{error}</p>}
      </form>}
  </section>
}
