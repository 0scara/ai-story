import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, time, useLoad } from './api'
import { Status } from './app'

type Arc={arc:number;job_id:string;start_position:number;end_position:number;title:string;summary:string;created:string}
export function RollingPlan({project}:{project:string}){
  const navigate=useNavigate()
  const history=useLoad<Arc[]>(`/creative/projects/${project}/arcs`)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const key=useRef<{hash:string;request:string}|null>(null)
  async function plan(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    const data={goal:form.get('goal'),target:Number(form.get('target')),chapters:Number(form.get('chapters'))}
    const submitter=(e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null
    const operation=submitter?.value==='sandbox'?'sandbox':'roll'
    const hash=JSON.stringify({operation,...data})
    if(key.current?.hash!==hash)key.current={hash,request:crypto.randomUUID()}
    setBusy(true);setError('')
    try{
      const result=await api<{id:string}>(`/creative/projects/${project}/${operation}`,{...data,request_key:key.current.request})
      navigate('/tasks/creative/'+result.id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <main className="page detail">
    <header className="page-title"><div><h1>后续剧情弧</h1><p>锁定已确认的设定、章节结尾与事实，规划并追加下一批章节。</p></div></header>
    <form className="form compose" onSubmit={e=>void plan(e)}>
      <label>接下来要推进的目标<textarea name="goal" required maxLength={1400} rows={3}/></label>
      <div className="field-grid">
        <label>新增章节数<input name="chapters" type="number" min={1} max={15} defaultValue={5} required/></label>
        <label>本批次目标字符数<input name="target" type="number" min={80} max={30000} defaultValue={10000} required/></label>
      </div>
      <p className="muted">完成前序章节的定稿和复核后可以追加。</p>
      <div className="actions">
        <button className="ai" value="roll" disabled={busy}>预览滚动规划任务</button>
        <button value="sandbox" disabled={busy}>预览剧情沙盘任务</button>
      </div>
      {error&&<Status error={error}/>}
    </form>
    {history.error&&<Status error={history.error}/>}
    <section className="task-section"><h2>已采纳的剧情弧</h2>
      {history.data?.length===0&&<p className="muted">暂无后续剧情弧</p>}
      {history.data?.map(arc=><article className="history-row" key={arc.arc}>
        <h3>{arc.title}</h3><p className="muted">第 {arc.start_position}–{arc.end_position} 章 · {time(arc.created)}</p>
        <p>{arc.summary}</p><Link className="text-link" to={'/tasks/creative/'+arc.job_id}>查看原始规划与依据</Link>
      </article>)}
    </section>
  </main>
}
