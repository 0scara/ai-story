import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, time, useLoad } from './api'
import { Status } from './app'
import { StartMarketReport } from './research'

type Source={id:string;platform:string;chart:string;methodology:string;url:string;license:string;enabled:number;snapshots:number;
  connector:string|null;last_attempt:string|null;last_status:string|null;last_error:string|null}
type Snapshot={id:string;captured:string;count:number;source_url?:string|null}
type Comparison={current:Snapshot;prior:Snapshot|null;entries:{rank:number;title:string;author:string;url:string;genre:string;excerpt:string;previous_rank:number|null;change:number|null}[]}
const entries=[['rank','榜单名次'],['title','作品标题'],['author','作者'],['url','证据网址'],['genre','原始题材标签'],['excerpt','原始摘要']] as const

export function Market(){
  const {sourceId}=useParams()
  const list=useLoad<Source[]>('/market/sources')
  const [creating,setCreating]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const navigate=useNavigate()
  async function create(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    setBusy(true);setError('')
    try{
      const source=await api<{id:string}>('/market/sources', Object.fromEntries(
        ['platform','chart','methodology','url','license'].map(key=>[key,data.get(key)])))
      setCreating(false);list.refresh();navigate('/discover/sources/'+source.id)
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  async function addApple(region:'us'|'hk'){
    setBusy(true);setError('')
    try{
      const result=await api<{id:string}>(`/market/connectors/apple-books-${region}-free`,{})
      list.refresh();setCreating(false);navigate('/discover/sources/'+result.id)
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  const selected=list.data?.find(s=>s.id===sourceId)
  return <main className="page">
    <header className="page-title"><div><h1>发现</h1><p>榜单快照与市场证据</p></div>
      <div className="actions"><Link className="text-link" to="/discover/ideas">创意工坊</Link>
      <Link className="text-link" to="/discover/reports">市场报告</Link>
            <button disabled={busy} onClick={()=>void addApple('us')}>添加 Apple Books 榜单</button>
      <button disabled={busy} onClick={()=>void addApple('hk')}>添加香港区 Apple Books 榜单</button>
      <button className="primary" onClick={()=>setCreating(!creating)}>登记来源</button></div></header>
    {creating&&<form className="form compose" onSubmit={e=>void create(e)}>
      <div className="field-grid">
        <label>平台<input name="platform" required maxLength={80}/></label>
        <label>榜单名称<input name="chart" required maxLength={100}/></label>
      </div>
      <label>采集口径<textarea name="methodology" required maxLength={500} rows={2}/></label>
      <label>来源网址<input name="url" type="url" required maxLength={1000}/></label>
      <label>使用许可与来源说明<input name="license" required maxLength={300}/></label>
      <button disabled={busy}>保存来源</button>{error&&<Status error={error}/>}
    </form>}
    {(list.error||(!creating&&error))&&<Status error={list.error||error}/>}
    {!list.data?.length&&!creating&&<section className="empty"><h2>暂无市场快照</h2><p>登记有权使用的榜单，再导入采集数据。</p></section>}
    {!!list.data?.length&&<div className="task-layout">
      <aside className="task-list" aria-label="榜单来源">{list.data.map(source=><Link key={source.id} className={source.id===sourceId?'active':''}
        to={'/discover/sources/'+source.id} onClick={()=>setCreating(false)}>
        <strong>{source.platform} · {source.chart}</strong><small>{source.snapshots} 期快照 · {source.enabled?'已启用':'已停用'}</small>
      </Link>)}</aside>
      {selected?<SourceDetail key={selected.id} source={selected} refresh={list.refresh}/>:
        <section className="empty"><p>选择榜单查看原始证据和同源排名变化。</p></section>}
    </div>}
  </main>
}

function SourceDetail({source,refresh}:{source:Source;refresh:()=>void}){
  const path=`/market/sources/${source.id}`
  const snapshots=useLoad<Snapshot[]>(path+'/snapshots')
  const [comparison,setComparison]=useState<Comparison|null>(null)
  const [importing,setImporting]=useState(false)
  const [rows,setRows]=useState(1)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function run(action:()=>Promise<void>){
    setBusy(true);setError('')
    try{await action()}catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function sync(){
    await run(async()=>{
      try{
        const result=await api<{id:string}>(path+'/sync',{})
        snapshots.refresh()
        setComparison(await api<Comparison>(path+'/snapshots/'+result.id))
      }finally{refresh()}
    })
  }
  async function upload(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    const captured=new Date(String(data.get('captured')))
    if(Number.isNaN(captured.getTime())){setError('请填写实际采集时间');return}
    const rowsData=Array.from({length:rows},(_,i)=>Object.fromEntries(entries.map(([key])=>
      [key,key==='rank'?Number(data.get(key+i)):String(data.get(key+i)??'')])))
    await run(async()=>{
      const result=await api<{id:string}>(path+'/snapshots',{captured:captured.toISOString(),entries:rowsData})
      setImporting(false);setRows(1);snapshots.refresh();refresh()
      setComparison(await api<Comparison>(path+'/snapshots/'+result.id))
    })
  }
  return <section className="task-detail">
    <div className="section-heading"><h2>{source.platform} · {source.chart}</h2>
      <div className="actions">{source.connector?<button className="primary" disabled={!source.enabled||busy} onClick={()=>void sync()}>在线采集快照</button>:
        <button disabled={!source.enabled||busy} onClick={()=>setImporting(!importing)}>导入榜单快照</button>}
        <button disabled={busy} onClick={()=>void run(async()=> {await api(path+'/state',{enabled:!source.enabled},'PUT');refresh()})}>
          {source.enabled?'停用来源':'启用来源'}</button></div></div>
    {source.last_attempt&&<p className="muted">上次采集 {time(source.last_attempt)} · {
      source.last_status==='ok'?'已入库':source.last_status==='failed'?'失败':'请求中'}</p>}
    {source.last_error&&<Status error={source.last_error}/>}
    <p>{source.methodology}</p><p className="muted">{source.license}</p>
    <a className="text-link" href={source.url} target="_blank" rel="noopener noreferrer">查看原始来源</a>
    {importing&&<form className="form task-section" onSubmit={e=>void upload(e)}>
      <label>实际采集时间<input name="captured" type="datetime-local" required/></label>
      {Array.from({length:rows},(_,i)=><fieldset key={i} className="form">
        <legend>条目 {i+1}</legend><div className="field-grid">
        {entries.filter(([key])=>key!=='excerpt').map(([key,label])=><label key={key}>{label}
          <input name={key+i} type={key==='rank'?'number':key==='url'?'url':'text'}
            defaultValue={key==='rank'?i+1:undefined} min={key==='rank'?1:undefined}
            required={['rank','title','url'].includes(key)} maxLength={key==='url'?1000:160}/></label>)}
        </div><label>原始摘要<textarea name={'excerpt'+i} maxLength={1200} rows={2}/></label>
      </fieldset>)}
      <div className="actions"><button type="button" onClick={()=>setRows(rows+1)} disabled={rows>=300}>增加条目</button>
        {rows>1&&<button type="button" onClick={()=>setRows(rows-1)}>移除末尾条目</button>}
        <button className="primary" disabled={busy}>保存快照</button></div>
    </form>}
    {error&&<Status error={error}/>}
    {snapshots.error&&<Status error={snapshots.error}/>}
    <section className="task-section"><h3>采集历史</h3>
      {!snapshots.data?.length&&<Status>{snapshots.data?'尚未导入快照':'正在读取…'}</Status>}
      <div className="actions">{snapshots.data?.map(s=><button key={s.id} disabled={busy}
        onClick={()=>void run(async()=>setComparison(await api<Comparison>(path+'/snapshots/'+s.id)))}>
        {time(s.captured)} · {s.count} 项</button>)}</div>
    </section>
    {comparison&&<section className="task-section"><div className="section-heading"><h3>{time(comparison.current.captured)} 的榜单证据</h3>
      <Link className="text-link" to={`/discover/ideas?source=${source.id}&snapshot=${comparison.current.id}`}>参考此快照构思</Link></div>
      <StartMarketReport key={comparison.current.id} source={source.id} snapshot={comparison.current.id}/>
      {comparison.current.source_url&&<a className="text-link" href={comparison.current.source_url} target="_blank" rel="noopener noreferrer">查看本期采集接口</a>}
      <p className="muted">{comparison.prior?`比较同一来源、同一口径的 ${time(comparison.prior.captured)} 快照。`:'只有一期快照，涨跌未知。'}</p>
      {comparison.entries.map(entry=><article className="history-row" key={entry.rank}>
        <div className="section-heading"><strong>第 {entry.rank} 名 · {entry.title}</strong>
          <small>{entry.change===null?'上期无对应记录':entry.change===0?'排名不变':entry.change>0?`上升 ${entry.change} 位`:`下降 ${-entry.change} 位`}</small></div>
        <p>{[entry.author,entry.genre].filter(Boolean).join(' · ')}</p>
        {entry.excerpt&&<p className="plain">{entry.excerpt}</p>}
        <a className="text-link" href={entry.url} target="_blank" rel="noopener noreferrer">查看原始证据</a>
      </article>)}
    </section>}
  </section>
}
