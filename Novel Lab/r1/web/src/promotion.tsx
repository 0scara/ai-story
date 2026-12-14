import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, time, useLoad } from './api'

export type PromotionInput={platform:string; goal:string; rule:{url:string;checked_on:string;summary:string}|null}
export type PromotionDraft={schedule:{day:number;action:string}[];promotional_copy:string;video:string}

export function PromotionPlans({project,available}:{project:string;available:boolean}){
  const path='/creative/projects/'+project+'/promotion'
  const history=useLoad<{revision:number;job_id:string;created:string}[]>(path)
  const navigate=useNavigate()
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [hasRule,setHasRule]=useState(false)
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const fields=new FormData(event.currentTarget)
    const get=(key:string)=>String(fields.get(key)??'').trim()
    const rule=hasRule?{url:get('url'),checked_on:get('checked_on'),summary:get('summary')}:null
    setBusy(true);setError('')
    try{
      const {id}=await api<{id:string}>(path,{platform:get('platform'),goal:get('goal'),rule,request_key:crypto.randomUUID()})
      navigate('/tasks/creative/'+id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <section className="panel task-section"><h2>发布运营</h2>
    {available?<details><summary>新建运营方案</summary>
      <form className="form compose" onSubmit={event=>void submit(event)}>
        <label>平台或渠道<input name="platform" required maxLength={100}/></label>
        <label>发布目标<textarea name="goal" required maxLength={600} rows={2}/></label>
        <label><input type="checkbox" checked={hasRule} onChange={event=>setHasRule(event.target.checked)}/>已有核验过的平台规则</label>
        {hasRule&&<>
          <label>规则来源网址<input type="url" name="url" maxLength={500} required/></label>
          <label>核验日期<input type="date" name="checked_on" required/></label>
          <label>规则摘要<textarea name="summary" required maxLength={900} rows={2}/></label>
        </>}
        <button className="ai" disabled={busy}>预览运营方案计划</button>
      </form>
    </details>:<p className="muted">先确认当前正式稿的成品资料，再生成运营方案。</p>}
    {(error||history.error)&&<p className="error" role="alert">{error||history.error}</p>}
    {history.data?.map(entry=><p key={entry.job_id}><Link className="text-link" to={'/tasks/creative/'+entry.job_id}>
      运营方案 V{entry.revision} · {time(entry.created)}</Link></p>)}
  </section>
}

export function PromotionPreview({input,draft}:{input:PromotionInput;draft?:PromotionDraft}){
  return <section className="task-section"><h3>{input.platform} · 运营方案</h3><p>{input.goal}</p>
    {input.rule?<><p>规则由作者核对 · {input.rule.checked_on}</p><p>{input.rule.summary}</p>
      <a className="text-link" href={input.rule.url} target="_blank" rel="noopener noreferrer">规则来源</a></>:
      <p>平台规则待核验。方案按通用发布安排起草。</p>}
    {draft&&<><p className="muted">发布前请复核文案中的事实、数据和平台要求。</p><h4>发布节奏</h4><ol>{draft.schedule.map(step=><li key={step.day}>
      第 {step.day+1} 天　{step.action}</li>)}</ol>
      <h4>推广文案</h4><p className="plain">{draft.promotional_copy}</p>
      <h4>短视频脚本</h4><p className="plain">{draft.video}</p></>}
  </section>
}
