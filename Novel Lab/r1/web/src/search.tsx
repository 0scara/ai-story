import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Search as SearchIcon } from 'lucide-react'
import { api } from './api'
import { Status } from './app'

type Results={
  projects:{id:string;title:string}[]
  chapters:{id:string;title:string;excerpt:string}[]
  facts:{fact_key:string;value:string;chapter_id:string}[]
  tasks:{id:string;title:string;kind:string}[]
}

export function Search(){
  const route=useLocation()
  const project=/^\/works\/([a-f0-9]{32})(?:\/|$)/.exec(route.pathname)?.[1]
  const dialog=useRef<HTMLDialogElement>(null)
  const field=useRef<HTMLInputElement>(null)
  const [opened,setOpened]=useState(false)
  const [query,setQuery]=useState('')
  const [result,setResult]=useState<Results|null>(null)
  const [error,setError]=useState('')
  function open(){
    if(dialog.current?.open)return
    dialog.current?.showModal();setOpened(true);field.current?.focus()
  }
  function close(){
    dialog.current?.close();setOpened(false)
  }
  useEffect(()=>{
    const keyboard=(e:KeyboardEvent)=>{
      if(!e.isComposing&&(e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){
        e.preventDefault();open()
      }
    }
    window.addEventListener('keydown',keyboard)
    return()=>window.removeEventListener('keydown',keyboard)
  },[])
  useEffect(()=>{
    if(!opened)return
    let active=true
    setResult(null);setError('')
    const timer=window.setTimeout(()=>{
      if(!query.trim())return
      const parameters=new URLSearchParams({q:query})
      if(project)parameters.set('project',project)
      api<Results>('/search?'+parameters).then(data=>{if(active)setResult(data)})
        .catch(e=>{if(active)setError((e as Error).message)})
    },180)
    return()=>{active=false;clearTimeout(timer)}
  },[opened,query,project])
  const any=result?Object.values(result).some(items=>items.length):false
  return <>
    <button className="search-button" type="button" aria-label="搜索（⌘K）" onClick={open}><SearchIcon size={16}/><span>搜索</span><kbd>⌘K</kbd></button>
    <dialog ref={dialog} className="search-dialog" onClose={()=>setOpened(false)}>
      <div className="section-heading"><h2>搜索</h2><button type="button" onClick={close}>关闭</button></div>
      <label className="form">关键词<input ref={field} value={query} onChange={e=>setQuery(e.target.value)} maxLength={120}
        placeholder={project?'本作品的章节、正文、事实或任务':'作品和任务名称'}/></label>
      {error&&<Status error={error}/>}
      {query.trim()&&!result&&!error&&<Status>正在搜索…</Status>}
      {result&&!any&&<Status>没有匹配项</Status>}
      {result&&<div className="item-list">
        {result.projects.map(work=><Link className="item" key={work.id} to={'/works/'+work.id} onClick={close}>{work.title}<small>作品</small></Link>)}
        {result.chapters.map(chapter=><Link className="item" key={chapter.id} to={`/works/${project}/${chapter.id}`} onClick={close}>
          <strong>{chapter.title}</strong><small>章节 {chapter.excerpt}</small></Link>)}
        {result.facts.map(fact=><Link className="item" key={fact.fact_key} to={`/works/${project}/${fact.chapter_id}/review`} onClick={close}>
          <strong>{fact.fact_key}</strong><small>故事事实 {fact.value}</small></Link>)}
        {result.tasks.map(task=><Link className="item" key={task.id} to={(task.kind==='rewrite'?'/tasks/':'/tasks/creative/')+task.id} onClick={close}>
          <strong>{task.title}</strong><small>创作任务</small></Link>)}
      </div>}
    </dialog>
  </>
}
