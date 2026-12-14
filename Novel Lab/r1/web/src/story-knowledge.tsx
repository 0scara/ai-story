import { useState } from 'react'
import { api, time, useLoad } from './api'
import type { Chapter } from './api'

const states=['知道','推测','不知道','误解'] as const
type Belief={character:string;chapter_id:string;state:typeof states[number];perception:string}
type Secret={title:string;truth:string;reveal_at:string|null;public_fact:string;reader_evidence?:string;terms:string[];beliefs:Belief[]}
type Timeline={head:number;revision:number;secrets:Secret[];history:{revision:number;created:string}[];verified:string[]}
const blank:Secret={title:'',truth:'',reveal_at:null,public_fact:'',terms:[],beliefs:[]}

export function StoryKnowledge({project}:{project:string}){
  const path=`/projects/${project}/story-knowledge`
  const data=useLoad<Timeline>(path)
  const chapters=useLoad<Chapter[]>(`/projects/${project}/chapters`)
  const [edit,setEdit]=useState<{base:number;items:Secret[]}|null>(null)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  function change(index:number,value:Partial<Secret>){
    setEdit(old=>old&&{...old,items:old.items.map((item,i)=>i===index?{...item,...value}:item)})
  }
  function load(version:number){
    setError('')
    void api<Timeline>(path+'?revision='+version).then(
      result=>setEdit({base:result.head,items:result.secrets}),err=>setError((err as Error).message))
  }
  return <section className="panel task-section">
    <h2>作者真相与人物知情</h2>
    {data.data&&<p>当前 V{data.data.head} · {data.data.secrets.length} 条秘密</p>}
    {!edit&&data.data?.secrets.map(item=><p key={item.title}>{item.title} · {
      data.data!.verified.includes(item.title)?'已匹配正式正文中的揭露证据':item.reveal_at?'已安排揭露，待核对正式正文':'保密'
    }</p>)}
    {!edit&&data.data&&<button onClick={()=>setEdit({base:data.data!.head,items:data.data!.secrets})}>编辑知情时间线</button>}
    {(error||data.error||chapters.error)&&<p role="alert">{error||data.error||chapters.error}</p>}
    {edit&&<form className="form" onSubmit={async event=>{
      event.preventDefault();setBusy(true);setError('')
      try{
        await api(path,{base:edit.base,secrets:edit.items.map(item=>({...item,terms:item.terms.map(term=>term.trim()).filter(Boolean)}))},'PUT')
        setEdit(null);data.refresh()
      }catch(err){setError((err as Error).message)}finally{setBusy(false)}
    }}>
      {edit.items.map((item,index)=><fieldset className="form" key={index}>
        <legend>{item.title||'新秘密'}</legend>
        <label>秘密名称<input value={item.title} maxLength={100} required onChange={e=>change(index,{title:e.target.value})}/></label>
        <label>仅作者可见的真相<textarea value={item.truth} maxLength={600} required onChange={e=>change(index,{truth:e.target.value})}/></label>
        <label>计划首次告诉读者的章节<select value={item.reveal_at??''} onChange={e=>change(index,{
          reveal_at:e.target.value||null,public_fact:e.target.value?item.public_fact:'',reader_evidence:e.target.value?item.reader_evidence:''
        })}><option value="">保密</option>{chapters.data?.map(ch=><option key={ch.id} value={ch.id}>{ch.position} · {ch.title}</option>)}</select></label>
        {item.reveal_at&&<label>读者可知道的信息<textarea required maxLength={400} value={item.public_fact}
          onChange={e=>change(index,{public_fact:e.target.value})}/></label>}
        {item.reveal_at&&<label>读者已知的原文证据<textarea maxLength={400} value={item.reader_evidence??''}
          onChange={e=>change(index,{reader_evidence:e.target.value})}/></label>}
        <label>提前揭露检查语句（填入读者可知信息后才解除保护，每行一条）<textarea value={item.terms.join('\n')}
          onChange={e=>change(index,{terms:e.target.value.split('\n')})}/></label>
        {item.beliefs.map((belief,i)=>{
          const revise=(value:Partial<Belief>)=>change(index,{beliefs:item.beliefs.map((old,n)=>n===i?{...old,...value}:old)})
          return <fieldset key={i} className="form"><legend>人物知情记录</legend>
            <div className="field-grid">
              <label>人物<input value={belief.character} required maxLength={60} onChange={e=>revise({character:e.target.value})}/></label>
              <label>从哪一章生效<select required value={belief.chapter_id} onChange={e=>revise({chapter_id:e.target.value})}>
                <option value="">选择章节</option>{chapters.data?.map(ch=><option key={ch.id} value={ch.id}>{ch.position} · {ch.title}</option>)}</select></label>
              <label>状态<select aria-label="人物知情状态" value={belief.state} onChange={e=>revise({state:e.target.value as Belief['state']})}>
                {states.map(state=><option key={state}>{state}</option>)}</select></label>
              <label>人物的实际判断<input value={belief.perception} maxLength={240}
                required={['推测','误解'].includes(belief.state)} onChange={e=>revise({perception:e.target.value})}/></label>
            </div>
            <button type="button" onClick={()=>change(index,{beliefs:item.beliefs.filter((_,n)=>n!==i)})}>移除此记录</button>
          </fieldset>
        })}
        <div className="actions">
          <button type="button" disabled={item.beliefs.length>=24} onClick={()=>change(index,{beliefs:[
            ...item.beliefs,{character:'',chapter_id:'',state:'不知道',perception:''}
          ]})}>添加人物知情记录</button>
          <button type="button" onClick={()=>setEdit({...edit,items:edit.items.filter((_,n)=>n!==index)})}>从新版本移除秘密</button>
        </div>
      </fieldset>)}
      <div className="actions">
        <button type="button" disabled={edit.items.length>=80} onClick={()=>setEdit({...edit,items:[...edit.items,blank]})}>添加秘密</button>
        <button type="button" disabled={busy} onClick={()=>setEdit(null)}>取消编辑</button>
        <button className="primary" disabled={busy}>保存知情版本</button>
      </div>
    </form>}
    {!edit&&!!data.data?.history.length&&<details><summary>历史版本</summary>
      {data.data.history.map(row=><p key={row.revision}>V{row.revision} · {time(row.created)}{' '}
        <button onClick={()=>load(row.revision)}>载入版本以编辑</button></p>)}
    </details>}
  </section>
}
