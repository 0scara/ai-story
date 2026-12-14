import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fileContent, time, useLoad } from './api'
import type { ModelResult, TaskState } from './api'
import { Status } from './app'

type Kind='market'|'corpus'
type Row={id:string;title:string;kind:Kind;state:TaskState;updated:string}
type Entry={rank:number;title:string;author:string;url:string;genre:string;change:number|null;previous_rank:number|null}
type Market={source:{platform:string;chart:string;methodology:string;url:string};current:{captured:string};prior:{captured:string}|null;
  question:string;count:number;compared:number;model_count:number;evidence:Entry[];tags:[string,number][]}
type Sample={title:string;origin:string;permission:string;permission_note:string;genre:string;chapters:{title:string;body:string}[]}
type CorpusSummary=Omit<Sample,'chapters'>&{chapters:{title:string;characters:number}[]}
type Hypothesis={kind:string;title:string;inference:string;validation:string;evidence:number[]}
type Finding={kind:string;analysis:string;quote:string}
type Method={title:string;technique:string;conditions:string;limitation:string;quote:string}
type Step={position:number;state:'queued'|'running'|'done'|'failed';attempts:number;error:string|null;
  input:{source?:number;chapter?:number;start?:number;end?:number};saved_methods:{choice:number;asset_id:string}[];
  output:{data:{hypotheses?:Hypothesis[];limitations?:string[];findings?:Finding[];methods?:Method[]};model_result:ModelResult}|null}
type Report=Row&{model:string;coverage:Record<Step['state'],number>;market?:Market;sources?:CorpusSummary[];duplicates?:string[];steps:Step[]}
const statuses:Record<TaskState,string>={plan:'待确认',queued:'排队中',running:'运行中',pausing:'正在暂停',paused:'已暂停',
  review:'待人工确认',done:'已确认',failed:'失败',cancelled:'已取消'}
const windowKinds={market:'市场报告',corpus:'拆书分析'}

function blank():Sample {
  return {title:'',origin:'',permission:'原创或自有权利',permission_note:'',genre:'',chapters:[{title:'正文',body:''}]}
}

export function ResearchHistory({kind}:{kind?:Kind}){
  const list=useLoad<Row[]>('/research'+(kind?'?kind='+kind:''))
  return <main className="page">
    <header className="page-title"><div><h1>{kind==='corpus'?'拆书工作台':kind==='market'?'市场研究报告':'研究任务'}</h1>
      <div className="actions"><Link className="text-link" to="/knowledge/corpus">拆书任务</Link>
        <Link className="text-link" to="/discover/reports">市场报告</Link>
        <Link className="text-link" to="/tasks">创作任务</Link></div></div>
      {kind==='market'&&<Link className="button" to="/discover">选择榜单快照</Link>}
    </header>
    {kind==='corpus'&&<CorpusForm/>}
    {list.error&&<Status error={list.error}/>}
    {list.data?.length===0&&<Status>暂无研究任务</Status>}
    <div className="item-list">{list.data?.map(row=><Link key={row.id} className="item" to={'/tasks/research/'+row.id}>
      <strong>{row.title}</strong><small>{windowKinds[row.kind]} · {statuses[row.state]} · {time(row.updated)}</small>
    </Link>)}</div>
  </main>
}

function CorpusForm(){
  const navigate=useNavigate()
  const [title,setTitle]=useState('')
  const [sources,setSources]=useState<Sample[]>([blank()])
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const request=useRef<{fingerprint:string;key:string}|null>(null)
  function edit(index:number, change:Partial<Sample>){
    setSources(rows=>rows.map((value,i)=>i===index?{...value,...change}:value))
  }
  async function load(index:number,file:File){
    edit(index,blank())
    const format=file.name.split('.').at(-1)?.toLowerCase()
    if(!format||!['txt','md','docx'].includes(format)||file.size>4_200_000){
      setError('请选择不超过 4.2 MB 的 TXT、Markdown 或 DOCX。');return
    }
    setBusy(true);setError('')
    try {
      const preview=await api<{title?:string;chapters:Sample['chapters'];notes?:string[]}>('/projects/import-preview',
        {format,content:await fileContent(file)})
      edit(index,{title:preview.title??file.name.replace(/\.[^.]+$/,'').slice(0,120),chapters:preview.chapters})
      if(preview.notes?.length)setError(preview.notes.join(' '))
    } catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const fingerprint=JSON.stringify({title,sources})
    if(request.current?.fingerprint!==fingerprint)request.current={fingerprint,key:crypto.randomUUID()}
    setBusy(true);setError('')
    try{
      const row=await api<{id:string}>('/research/corpus',{title,sources,request_key:request.current.key})
      navigate('/tasks/research/'+row.id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <form className="form compose" onSubmit={e=>void submit(e)}>
    <label>批次名称<input value={title} required maxLength={120} onChange={e=>setTitle(e.target.value)}/></label>
    <p className="muted">只导入有权分析的材料。模型调用在本机执行。总长上限 90,000 字符。</p>
    {sources.map((sample,index)=><fieldset className="form" key={index} disabled={busy}><legend>素材 {index+1}</legend>
      <label>从文件读取<input type="file" accept=".txt,.md,.docx" onChange={e=>{const f=e.target.files?.[0];if(f)void load(index,f)}}/></label>
      <div className="field-grid">
        <label>素材名称<input required maxLength={120} value={sample.title} onChange={e=>edit(index,{title:e.target.value})}/></label>
        <label>来源或链接<input required maxLength={180} value={sample.origin} onChange={e=>edit(index,{origin:e.target.value})}/></label>
        <label>使用依据<select value={sample.permission} onChange={e=>edit(index,{permission:e.target.value})}>
          {['原创或自有权利','已获授权','核实为公版'].map(value=><option key={value}>{value}</option>)}</select></label>
        <label>许可说明<input required maxLength={240} value={sample.permission_note} onChange={e=>edit(index,{permission_note:e.target.value})}/></label>
        <label>题材（可选）<input maxLength={60} value={sample.genre} onChange={e=>edit(index,{genre:e.target.value})}/></label>
      </div>
      {sample.chapters.length===1?<label>正文<textarea required minLength={40} maxLength={120000} rows={6}
        value={sample.chapters[0].body} onChange={e=>edit(index,{chapters:[{...sample.chapters[0],body:e.target.value}]})}/></label>:
        <details><summary>已读入 {sample.chapters.length} 章</summary>
          {sample.chapters.map((chapter,i)=><p key={i}>{chapter.title} · {chapter.body.length} 字符</p>)}
        </details>}
    </fieldset>)}
    <div className="actions">
      {sources.length<6&&<button type="button" disabled={busy} onClick={()=>setSources(rows=>[...rows,blank()])}>添加素材</button>}
      {sources.length>1&&<button type="button" disabled={busy} onClick={()=>setSources(rows=>rows.slice(0,-1))}>移除最后一个素材</button>}
      <button className="primary" disabled={busy}>预览拆书计划</button>
    </div>
    {error&&<Status error={error}/>}
  </form>
}

export function StartMarketReport({source,snapshot}:{source:string;snapshot:string}){
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const navigate=useNavigate()
  const req=useRef(crypto.randomUUID())
  async function start(){
    setBusy(true);setError('')
    try{
      const row=await api<{id:string}>('/research/market',{request_key:req.current,source_id:source,snapshot_id:snapshot})
      navigate('/tasks/research/'+row.id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <>
    <button className="ai" type="button" disabled={busy} onClick={()=>void start()}>预览市场报告计划</button>
    {error&&<Status error={error}/>}
  </>
}

export function ResearchJob(){
  const {jobId=''}=useParams()
  const state=useLoad<Report>('/research/'+jobId)
  return <main className="page"><header className="page-title"><div><h1>研究任务</h1>
    <div className="actions"><Link className="text-link" to="/knowledge/corpus">拆书工作台</Link>
      <Link className="text-link" to="/discover/reports">市场报告</Link></div></div></header>
    {state.data?<ResearchDetail key={jobId} result={state.data} refresh={state.refresh}/>:<Status error={state.error}/>}
  </main>
}

function ResearchDetail({result,refresh}:{result:Report;refresh:()=>void}){
  const {id,state,market,sources,steps,coverage}=result
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  useEffect(()=>{
    if(!['running','pausing','queued'].includes(state)) return
    const timer=window.setInterval(refresh,1200)
    return()=>clearInterval(timer)
  },[state,refresh])
  async function call(path:string,value:unknown){
    setBusy(true);setError('')
    try{await api('/research/'+id+'/'+path,value);refresh()}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const act=(action:string)=>void call('actions',{action})
  return <section className="task-detail">
    <div className="section-heading"><h2>{result.title}</h2><span>{statuses[state]}</span></div>
    <p>{windowKinds[result.kind]} · 本机 {result.model} · 已保存 {coverage.done} / {steps.length} 步
      {coverage.failed>0&&' · '+coverage.failed+' 步失败'}</p>
    <div className="actions task-section">
      {state==='plan'&&<button className="primary" disabled={busy} onClick={()=>act('confirm')}>确认并执行</button>}
      {['running','queued'].includes(state)&&<button disabled={busy} onClick={()=>act('pause')}>暂停</button>}
      {state==='paused'&&<button disabled={busy} onClick={()=>act('resume')}>继续研究</button>}
      {state==='review'&&<button className="primary" disabled={busy} onClick={()=>act('accept')}>确认报告</button>}
      {['plan','queued','running','pausing','paused','review'].includes(state)&&
        <button disabled={busy} onClick={()=>{if(window.confirm('取消任务？已保存的分段可以继续查看。'))act('cancel')}}>取消任务</button>}
    </div>
    {error&&<Status error={error}/>}
    {market&&<section className="task-section"><h3>已观测数据</h3>
      <p>{market.source.methodology}</p><p>{market.question}</p>
      <p>{time(market.current.captured)} · 快照 {market.count} 条 · 模型分析前 {market.model_count} 条。{
        market.prior?`可匹配上期记录 ${market.compared} 条。`:'缺少同口径上期记录，变化未知。'}</p>
      {market.tags.length>0&&<p>来源标签计数　{market.tags.map(([tag,n])=>tag+' '+n).join('、')}</p>}
      <details><summary>打开原始证据</summary>
        {market.evidence.map(entry=><p key={entry.rank}>第 {entry.rank} 名　
          <Evidence entry={entry}/>　{entry.change===null?'变化未知':`变动 ${entry.change===0?'0':entry.change>0?'+'+entry.change:entry.change} 位`}</p>)}
      </details>
    </section>}
    {sources&&<section className="task-section"><h3>素材与许可</h3>
      {sources.map((source,i)=><p key={i}>{source.title} · {source.origin} · {source.permission} · {source.permission_note}</p>)}
      {!!result.duplicates?.length&&<p>已跳过重复素材　{result.duplicates.join('、')}</p>}
    </section>}
    {steps.map(step=>{
      const source=step.input.source===undefined?undefined:sources?.[step.input.source]
      const chapter=step.input.chapter===undefined?undefined:source?.chapters[step.input.chapter]
      const output=step.output?.data
      return <section className="task-section" key={step.position}>
        <h3>{source?`${source.title} · ${chapter?.title} · 字符 ${(step.input.start??0)+1}–${step.input.end}`:'模型推断与验证建议'}</h3>
        {step.error&&<p className="error">{step.error} · 尝试 {step.attempts} 次</p>}
        {!output&&step.state!=='failed'&&<p className="muted">{state==='cancelled'?'任务已取消，此段未生成结果':step.state==='running'?'本机模型正在分析':'等待执行'}</p>}
        {output?.hypotheses?.map((item,index)=><article key={index} className="history-row">
          <h4>{item.kind} · {item.title}</h4><p>{item.inference}</p><p>验证建议　{item.validation}</p>
          <div className="actions">{item.evidence.map((rank,i)=>{
            const entry=market?.evidence.find(e=>e.rank===rank)
            return entry?<Evidence key={i} entry={entry}/>:null
          })}</div>
        </article>)}
        {!!output?.limitations?.length&&<p>局限　{output.limitations.join('；')}</p>}
        {!!output?.findings?.length&&<ol className="timeline">{output.findings.map((item,i)=><li key={i}>
          <div><strong>{item.kind}</strong><p>{item.analysis}</p><small>原文证据「{item.quote}」</small></div>
        </li>)}</ol>}
        {output?.methods?.map((method,index)=>{
          const saved=step.saved_methods.find(row=>row.choice===index)
          return <article className="history-row" key={index}><h4>{method.title}</h4>
            <p>{method.technique}</p><p>适用　{method.conditions}</p><p>局限　{method.limitation}</p>
            <small>原文证据「{method.quote}」</small>
            <div className="actions">{saved?<Link className="text-link" to={'/knowledge/assets/'+saved.asset_id}>查看已保存的停用候选</Link>:
              ['review','done'].includes(state)&&<button disabled={busy} onClick={()=>void call('methods',{position:step.position,choice:index})}>保存为候选技法</button>}</div>
          </article>
        })}
        {step.output&&<small>{step.output.model_result.elapsed_ms} 毫秒 · 输出 {step.output.model_result.output_tokens??'未知'} Token</small>}
      </section>
    })}
  </section>
}

function Evidence({entry}:{entry:Entry}){
  return <a className="text-link" href={entry.url} target="_blank" rel="noopener noreferrer">{entry.title}</a>
}
