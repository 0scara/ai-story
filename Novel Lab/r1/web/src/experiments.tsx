import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, time, useLoad } from './api'
import type { AssetChoice, ModelResult, Profile } from './api'
import { Status } from './app'

type State='plan'|'queued'|'running'|'pausing'|'paused'|'review'|'revealed'|'cancelled'
type Row={id:string;title:string;state:State;updated:string}
type Sample={
  id:string;position:number;state:string;body:string|null;scores:number[]|null;notes:string|null
  arm?:string;config?:Profile&{temperature:number};assets?:{name:string;revision:number}[]
  attempts?:number;result?:ModelResult;error?:string
}
type Experiment=Row&{input:string;context:string;target:number;rubric:string[];sample_count:number;completed_count:number;samples:Sample[]}
const labels:Record<State,string>={plan:'计划待确认',queued:'已排队',running:'运行中',pausing:'正在暂停',
  paused:'已暂停',review:'待人工盲评',revealed:'已揭盲',cancelled:'已取消'}

export function Experiments() {
  const {experimentId}=useParams()
  const list=useLoad<Row[]>('/experiments')
  const [creating,setCreating]=useState(false)
  const navigate=useNavigate()
  const refresh=list.refresh
  useEffect(()=>{refresh();const timer=setInterval(refresh,3000);return()=>clearInterval(timer)},[experimentId,refresh])
  return <main className="page"><header className="page-title"><div>
    <h1>写作实验</h1>
    <nav aria-label="知识库功能" className="actions"><Link className="text-link" to="/knowledge">旧版资产</Link>
      <Link className="text-link" to="/knowledge/assets">Prompt 与 Skill</Link></nav>
    </div><button className="primary" onClick={()=>setCreating(!creating)}>新建对照实验</button></header>
    {creating?<ExperimentForm onSaved={id=>{setCreating(false);refresh();navigate('/knowledge/experiments/'+id)}}/>:
      experimentId?<ExperimentDetail key={experimentId} id={experimentId} changed={refresh}/>:null}
    {list.error&&<Status error={list.error}/>}
    {!list.data?.length&&!creating&&<Status>{list.data?'暂无实验':'正在读取…'}</Status>}
    <div className="item-list">{list.data?.map(row=><Link className="item" key={row.id} onClick={()=>setCreating(false)}
      to={'/knowledge/experiments/'+row.id}><strong>{row.title}</strong><small>{labels[row.state]} · {time(row.updated)}</small></Link>)}</div>
  </main>
}

function ExperimentForm({onSaved}:{onSaved:(id:string)=>void}) {
  const assets=useLoad<AssetChoice[]>('/knowledge/assets')
  const setting=useLoad<{profile:Profile|null}>('/models/profile')
  const [arms,setArms]=useState(2)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data=new FormData(event.currentTarget)
    const val=(key:string)=>String(data.get(key)??'').trim()
    const variants=Array.from({length:arms},(_,i)=>{
      const choice=assets.data?.find(a=>a.id===val('asset'+i))
      return {model:val('model'+i)||null,temperature:val('temperature'+i)?Number(val('temperature'+i)):null,
        assets:choice?[{id:choice.id,revision:choice.revision}]:[]}
    })
    const plan={title:val('title'),input:val('input'),context:val('context'),target:Number(val('target')),
      repeats:Number(val('repeats')),rubric:val('rubric').split('\n').map(s=>s.trim()).filter(Boolean),arms:variants}
    const storageKey='novel-experiment-pending'
    const fingerprint=JSON.stringify(plan)
    let key=crypto.randomUUID()
    try{
      const pending=JSON.parse(sessionStorage.getItem(storageKey)??'null')
      if(pending?.fingerprint===fingerprint)key=pending.key
      sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,key}))
    }catch{/* Continue with an in-memory request key. */}
    setBusy(true);setError('')
    try{
      const saved=await api<{id:string}>('/experiments',{...plan,request_key:key})
      try{sessionStorage.removeItem(storageKey)}catch{/* Storage may be disabled. */}
      onSaved(saved.id)
    }catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  const chosen=assets.data?.filter(a=>a.enabled&&['通用','主笔'].includes(a.role))??[]
  return <form className="form compose" onSubmit={save}>
    <label>实验名称<input name="title" required maxLength={120}/></label>
    <label>固定写作任务<textarea name="input" required rows={3} maxLength={2200}/></label>
    <label>固定背景<textarea name="context" rows={2} maxLength={4500}/></label>
    <label>评价维度（每行一项）<textarea name="rubric" required rows={3} defaultValue={'画面感\n叙事节奏'}/></label>
    <div className="field-grid">
      <label>目标字符数<input name="target" required type="number" min={50} max={1200} defaultValue={140}/></label>
      <label>每个方案的样本数<input name="repeats" required type="number" min={1} max={3} defaultValue={1}/></label>
    </div>
    {Array.from({length:arms},(_,i)=><fieldset key={i} className="form">
      <legend>方案 {i+1}</legend>
      <div className="field-grid">
        <label>本机模型标识<input name={'model'+i} placeholder={setting.data?.profile?.model??'使用设置中的模型'} maxLength={160}/></label>
        <label>温度（可选）<input name={'temperature'+i} type="number" min={0} max={2} step={0.01} placeholder="跟随当前设置"/></label>
      </div>
      <label>写作资产<select aria-label="写作资产" name={'asset'+i}><option value="">无附加写作资产</option>
        {chosen.map(a=><option key={a.id} value={a.id}>{a.name} V{a.revision}</option>)}</select></label>
    </fieldset>)}
    {setting.data?.profile===null&&<Status error="请先在设置中保存一个本机写作模型"/>}
    <div className="actions">{arms<4&&<button type="button" onClick={()=>setArms(arms+1)}>增加方案</button>}
      {arms>2&&<button type="button" onClick={()=>setArms(arms-1)}>移除末尾方案</button>}
      <button className="primary" disabled={busy||!setting.data?.profile}>保存实验计划</button></div>
    {error&&<Status error={error}/>}
  </form>
}

function ExperimentDetail({id,changed}:{id:string;changed:()=>void}) {
  const result=useLoad<Experiment>('/experiments/'+id)
  const refresh=result.refresh
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const status=result.data?.state
  useEffect(()=>{
    if(!status||!['queued','running','pausing'].includes(status))return
    const timer=setInterval(refresh,1250);return()=>clearInterval(timer)
  },[refresh,status])
  if(!result.data)return <Status error={result.error}/>
  const item=result.data
  const active=['plan','queued','running','pausing','paused'].includes(item.state)
  const ready=item.samples.filter(s=>s.state==='completed')
  async function action(command:string){
    setBusy(true);setError('')
    try{await api(`/experiments/${id}/actions`,{action:command});refresh();changed()}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <section className="panel">
    <div className="section-heading"><h2>{item.title}</h2><span>{labels[item.state]}</span></div>
    <p className="plain">{item.input}</p><p className="muted">{item.target} 目标字符 · {item.sample_count} 个样本 · {item.completed_count} 已生成</p>
    {item.context&&<details><summary>锁定的背景资料</summary><p className="plain">{item.context}</p></details>}
    <div className="actions task-section">
      {item.state==='plan'&&<button className="primary" disabled={busy} onClick={()=>void action('confirm')}>确认并执行</button>}
      {['queued','running'].includes(item.state)&&<button disabled={busy} onClick={()=>void action('pause')}>暂停</button>}
      {item.state==='paused'&&<button disabled={busy} onClick={()=>void action('resume')}>恢复</button>}
      {active&&<button disabled={busy} onClick={()=>{if(window.confirm('取消尚未完成的样本生成？'))void action('cancel')}}>取消实验</button>}
      {item.state==='review'&&<button className="primary" disabled={busy||ready.some(s=>!s.scores)} onClick={()=>void action('reveal')}>结束评分并揭盲</button>}
    </div>
    {error&&<Status error={error}/>}
    {item.state==='review'&&<p className="muted">每项 1 至 5 分。为全部可用样本评分后可揭盲。</p>}
    {['review','revealed','cancelled'].includes(item.state)&&item.samples.map(s=><SampleCard key={s.id} item={item} sample={s} refresh={refresh}/>)}
  </section>
}

function SampleCard({item,sample,refresh}:{item:Experiment;sample:Sample;refresh:()=>void}){
  const [saving,setSaving]=useState(false)
  const [error,setError]=useState('')
  async function score(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    setSaving(true);setError('')
    try{await api(`/experiments/${item.id}/samples/${sample.id}/score`,
      {scores:item.rubric.map((_,i)=>Number(data.get('score'+i))),notes:data.get('notes')},'PUT');refresh()}
    catch(err){setError((err as Error).message)}finally{setSaving(false)}
  }
  return <section className="task-section">
    <div className="section-heading"><h3>样本 {sample.position}</h3>
      {sample.body&&<small>{[...sample.body].length} 字符</small>}</div>
    {sample.body?<p className="plain">{sample.body}</p>:<p className="muted">无可用正文</p>}
    {item.state==='review'&&sample.body&&<form className="form" onSubmit={score}>
      <div className="field-grid">{item.rubric.map((name,i)=><label key={name}>{name}<input name={'score'+i} type="number"
        required min={1} max={5} defaultValue={sample.scores?.[i]}/></label>)}</div>
      <label>评语<textarea name="notes" rows={2} maxLength={2000} defaultValue={sample.notes??''}/></label>
      <button disabled={saving}>{sample.scores?'更新评分':'保存评分'}</button>
    </form>}
    {item.state==='revealed'&&<>
      <p>{sample.arm} · {sample.config?.model} · 温度 {sample.config?.temperature} · 尝试 {sample.attempts} 次</p>
      {!!sample.assets?.length&&<p>写作资产 {sample.assets.map(a=>a.name+' V'+a.revision).join('、')}</p>}
      {sample.result&&<p className="muted">{sample.result.elapsed_ms} 毫秒 · 输入 {sample.result.input_tokens??'未知'} / 输出 {sample.result.output_tokens??'未知'} Token</p>}
      {sample.scores&&<p>{item.rubric.map((r,i)=>r+' '+sample.scores?.[i]+'分').join(' · ')}</p>}
      {sample.notes&&<p className="plain">{sample.notes}</p>}{sample.error&&<Status error={sample.error}/>}
    </>}
    {error&&<Status error={error}/>}
  </section>
}
