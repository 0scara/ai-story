import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, time, useLoad } from './api'
import { Status } from './app'

type Revision={mode:string;revision:number;guidance:string;source:string;created:string}
type AuthorData={current:Revision|null;active:{scope:string;revision:number;guidance:string}|null;history:Revision[];
  observations:{sample:number;accepted:number;rejected:number;eligible:number;median_length_ratio:number|null;suggestion:string|null}}

export function AuthorPage(){
  return <main className="page"><header className="page-title"><div><h1>作者写作偏好</h1>
    <Link className="text-link" to="/knowledge">知识库</Link></div></header><AuthorProfile/></main>
}

export function AuthorProfile({project}:{project?:string}){
  const response=useLoad<AuthorData>('/author/profile'+(project?'?project_id='+project:''))
  return response.data?<ProfileForm key={(project??'global')+':'+(response.data.current?.revision??0)}
    project={project} data={response.data} refresh={response.refresh}/>:<Status error={response.error}/>
}

function ProfileForm({project,data,refresh}:{project?:string;data:AuthorData;refresh:()=>void}){
  const [mode,setMode]=useState(data.current?.mode??(project?'inherit':'off'))
  const [guidance,setGuidance]=useState(data.current?.guidance??'')
  const [source,setSource]=useState('作者手动确认')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault();setBusy(true);setError('')
    try{
      await api('/author/profile',{project_id:project??null,base:data.current?.revision??0,mode,guidance,source},'PUT')
      refresh()
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const evidence=data.observations
  return <section className="panel task-section">
    <h2>{project?'本作品的写作偏好':'全局写作偏好'}</h2>
    <p>{data.active?`当前启用 ${data.active.scope==='global'?'全局':'作品'} V${data.active.revision}`:'当前未启用偏好'}。新任务会保存所使用的版本。</p>
    <form className="form" onSubmit={event=>void save(event)}>
      <label>使用方式<select aria-label="使用方式" value={mode} onChange={event=>setMode(event.target.value)}>
        {project&&<option value="inherit">继承全局</option>}
        <option value="apply">{project?'仅在本作品使用':'供未设覆盖的作品使用'}</option>
        <option value="off">{project?'在本作品停用':'停用全局偏好'}</option>
      </select></label>
      <label>写作偏好<textarea required={mode==='apply'} maxLength={1500} rows={4}
        value={guidance} onChange={event=>setGuidance(event.target.value)}/></label>
      <label>确认依据<input required maxLength={180} value={source} onChange={event=>setSource(event.target.value)}/></label>
      <button className="primary" disabled={busy}>确认并保存偏好版本</button>
    </form>
    {error&&<Status error={error}/>}
    <section className="task-section"><h3>近期编辑记录</h3>
      <p>最近 {evidence.sample} 条有决定的单段提案，采纳 {evidence.accepted} 条，拒绝 {evidence.rejected} 条。</p>
      {evidence.median_length_ratio!==null&&<p>{evidence.eligible} 条可比较的采纳提案，修改后与原段落的长度比中位数为 {evidence.median_length_ratio}。</p>}
      {evidence.suggestion&&<p className="muted">{evidence.suggestion}</p>}
    </section>
    {data.history.length>0&&<section className="task-section"><h3>历史版本</h3>
      {data.history.map(row=><details key={row.revision}><summary>V{row.revision} · {time(row.created)} · {row.source}</summary>
        <p className="plain">{row.guidance||'该版本未填写写作偏好'}</p>
        <button onClick={()=>{setMode(row.mode);setGuidance(row.guidance);setSource('参考历史偏好 V'+row.revision)}}>载入编辑</button>
      </details>)}
    </section>}
  </section>
}
