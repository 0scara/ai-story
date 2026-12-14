import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, useLoad } from './api'

import type { StyleMetrics } from './api'

type Version={revision:number;title:string;viewpoint:string;guidance:string;metrics:StyleMetrics;
  source:{origin:string;permission:string;note:string}}
type Baselines={head:Version|null;selected:Version|null;bound:number|null;history:{revision:number}[]}

export function Metrics({value}:{value:StyleMetrics}){
  const sizes=value.sentence_lengths
  return <dl className="facts">
    <div><dt>文字 / 句子 / 段落</dt><dd>{value.characters} / {value.sentences} / {value.paragraphs}</dd></div>
    <div><dt>短 / 中 / 长句</dt><dd>{sizes.short} / {sizes.medium} / {sizes.long}</dd></div>
    <div><dt>句长中位数</dt><dd>{value.median_sentence}</dd></div>
    <div><dt>引号内文字</dt><dd>{value.dialogue_percent}%</dd></div>
    <div><dt>叙述分句长度中位数</dt><dd>{value.median_narrative_clause}</dd></div>
    <div><dt>常见标点次数</dt><dd>{Object.entries(value.punctuation).filter(([,n])=>n>0).map(([mark,n])=>mark+' '+n).join('　')||'0'}</dd></div>
  </dl>
}

export function StyleBaseline({project}:{project:string}){
  const path=`/projects/${project}/style`
  const [selection,setSelection]=useState('')
  const data=useLoad<Baselines>(path+(selection?'?revision='+selection:''))
  const [editing,setEditing]=useState(false)
  const [newSample,setNewSample]=useState(false)
  const [preview,setPreview]=useState<StyleMetrics|null>(null)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const head=data.data?.head
  const selected=data.data?.selected
  const sampleForm=(fields:FormData)=>({
    origin:fields.get('origin'),permission:fields.get('permission'),note:fields.get('note'),text:fields.get('sample')
  })
  async function work(fn:()=>Promise<void>){
    setBusy(true);setError('')
    try{await fn()}catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }
  async function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const values=new FormData(event.currentTarget)
    await work(async()=>{
      await api(path,{base:head?.revision??0,title:values.get('title'),viewpoint:values.get('viewpoint'),
        guidance:values.get('guidance'),sample:!head||newSample?sampleForm(values):null},'PUT')
      setSelection('');setEditing(false);setPreview(null);data.refresh()
    })
  }
  function bind(revision:number|null){
    void work(async()=>{
      await api(path+'/binding',{expected:data.data?.bound??null,revision},'PUT')
      data.refresh()
    })
  }
  return <section className="panel task-section"><h2>文风指纹与表达基准</h2>
    {(error||data.error)&&<p role="alert">{error||data.error}</p>}
    {data.data&&<p>{data.data.bound===null?'当前作品未使用文风基准':`当前作品锁定 V${data.data.bound}`}</p>}
    {!editing&&data.data&&<div className="actions">
      <button onClick={()=>{setEditing(true);setNewSample(false);setPreview(null)}}>{head?'编辑最新基准':'新建文风基准'}</button>
      {selected&&selected.revision!==data.data.bound&&<button disabled={busy} onClick={()=>bind(selected.revision)}>锁定此版本</button>}
      {data.data.bound!==null&&<button disabled={busy} onClick={()=>bind(null)}>停用文风基准</button>}
    </div>}
    {!editing&&!!data.data?.history.length&&<label>查看版本
      <select value={selection} onChange={e=>setSelection(e.target.value)}>
        <option value="">最新版本</option>{data.data.history.map(row=><option key={row.revision} value={row.revision}>V{row.revision}</option>)}
      </select>
    </label>}
    {!editing&&selected&&<div className="task-section">
      <h3>{selected.title} · V{selected.revision}</h3><p>{selected.viewpoint}</p><p className="plain">{selected.guidance}</p>
      <p>{selected.source.origin} · {selected.source.permission} · {selected.source.note}</p>
      <Metrics value={selected.metrics}/>
    </div>}
    {editing&&<form className="form compose" onSubmit={save} onChange={()=>setPreview(null)}><fieldset className="form" disabled={busy}>
      <label>基准名称<input name="title" required maxLength={100} defaultValue={head?.title}/></label>
      <label>叙述视角<input name="viewpoint" required maxLength={200} defaultValue={head?.viewpoint}/></label>
      <label>写作与精修指导<textarea name="guidance" required maxLength={1000} rows={4} defaultValue={head?.guidance}/></label>
      {head&&<label><input type="checkbox" checked={newSample} onChange={e=>setNewSample(e.target.checked)}/> 使用新样稿</label>}
      {(!head||newSample)&&<>
        <label>样稿来源<input name="origin" required maxLength={240}/></label>
        <label>使用依据<select name="permission">{['原创或自有权利','已获授权','核实为公版'].map(value=><option key={value}>{value}</option>)}</select></label>
        <label>权利说明<input name="note" required maxLength={350}/></label>
        <label>样稿正文<textarea name="sample" required minLength={120} maxLength={28000} rows={6}/></label>
        <p className="muted">作品保留来源和统计结果。样稿正文仅用于本机统计。</p>
        <button type="button" disabled={busy} onClick={event=>{
          const form=event.currentTarget.form
          if(form)void work(async()=>setPreview(await api<StyleMetrics>(path+'/preview',sampleForm(new FormData(form)))))
        }}>预览文风统计</button>
        {preview&&<Metrics value={preview}/>}
      </>}
      <div className="actions"><button type="button" disabled={busy} onClick={()=>setEditing(false)}>取消</button>
        <button className="primary" disabled={busy}>保存基准版本</button></div>
    </fieldset></form>}
  </section>
}
