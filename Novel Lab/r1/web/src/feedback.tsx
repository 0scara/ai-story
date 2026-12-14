import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, useLoad } from './api'

const categories=['喜欢','弃读','期待','问题'] as const
type Category=typeof categories[number]
type Entry={id:string;source:string;permission:string;period_start:string;period_end:string;starts:number|null;
  completes:number|null;completion:number|null;comments:{kind:Category;summary:string}[]}
type Source={source:string;comment_snapshot_id:string|null;metric_snapshot_id:string|null;counts:Record<Category,number>;
  change:{previous_id:string;value:number}|null;suggestions:string[]}
const percent=(value:number)=>new Intl.NumberFormat('zh-CN',{maximumFractionDigits:1}).format(value*100)

export function ReaderFeedback({project}:{project:string}){
  const path='/projects/'+project+'/reader-feedback'
  const state=useLoad<{snapshots:Entry[];sources:Source[]}>(path)
  const [error,setError]=useState('')
  const [open,setOpen]=useState(false)
  const [busy,setBusy]=useState(false)
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const form=new FormData(event.currentTarget)
    const text=(name:string)=>String(form.get(name)??'').trim()
    const count=(name:string)=>text(name)===''?null:Number(text(name))
    setBusy(true);setError('')
    try{
      await api(path,{source:text('source'),permission:text('permission'),period_start:text('period_start'),
        period_end:text('period_end'),starts:count('starts'),completes:count('completes'),
        comments:categories.flatMap(kind=>text(kind).split('\n').map(line=>line.trim()).filter(Boolean)
          .map(summary=>({kind,summary})))})
      setOpen(false);state.refresh()
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const period=(id:string|null)=>{
    const row=state.data?.snapshots.find(item=>item.id===id)
    return row?`${row.period_start} 至 ${row.period_end}`:null
  }
  return <main className="page detail">
    <header className="page-title"><div><h1>读者反馈</h1></div>
      <button disabled={busy} onClick={()=>{setError('');setOpen(!open)}}>{open?'收起表单':'录入反馈'}</button></header>
    {open&&<form className="form compose" onSubmit={event=>void submit(event)}>
      <label>数据来源和统计口径<input name="source" required maxLength={120} placeholder="例如试读组 A · 按实际读者人数"/></label>
      <label>数据权限<select name="permission"><option>本人统计</option><option>已获授权</option></select></label>
      <div className="field-grid">
        <label>统计起日<input name="period_start" type="date" required/></label>
        <label>统计止日<input name="period_end" type="date" required/></label>
        <label>阅读人数<input name="starts" type="number" min={1} max={1000000000}/></label>
        <label>读完人数<input name="completes" type="number" min={0} max={1000000000}/></label>
      </div>
      <p className="muted">可以仅录入评论摘要。请每行填写一条，省略姓名、账号及联系方式。</p>
      <div className="field-grid">{categories.map(kind=><label key={kind}>{kind}<textarea name={kind} rows={2}/></label>)}</div>
      <button className="primary" disabled={busy}>保存反馈快照</button>
    </form>}
    {(error||state.error)&&<p role="alert" className="error">{error||state.error}</p>}
    {state.data?.snapshots.length===0&&<p className="muted">暂无反馈快照。</p>}
    {state.data?.sources.map(source=><section className="panel task-section" key={source.source}>
      <h2>{source.source}</h2>
      <p>{period(source.comment_snapshot_id)??'暂无评论摘要'} · {categories.map(kind=>kind+' '+source.counts[kind]+' 条').join(' · ')}</p>
      <p>{source.change
        ?`阅读统计 ${period(source.metric_snapshot_id)} · 读完率较同来源等长周期变化 `+(source.change.value>0?'+':'')+percent(source.change.value)+' 个百分点'
        :'没有同来源、等长且不重叠的阅读数据可供比较。'}</p>
      {!!source.suggestions.length&&<><h3>后续核对建议</h3><ul>{source.suggestions.map(item=><li key={item}>{item}</li>)}</ul></>}
      <details><summary>反馈原始记录</summary>{state.data?.snapshots.filter(row=>row.source===source.source).map(row=>
        <article className="task-section" key={row.id}>
          <h3>{row.period_start} 至 {row.period_end}{row.id===source.change?.previous_id?'（对照期）':''}</h3>
          <p>{row.permission} · {row.comments.length} 条评论摘要{row.completion===null?'':` · ${row.starts} 人阅读 · ${row.completes} 人读完 · ${percent(row.completion)}% 读完率`}</p>
          {row.comments.map(comment=><p key={comment.summary}><strong>{comment.kind}</strong>　{comment.summary}</p>)}
        </article>)}</details>
    </section>)}
  </main>
}
