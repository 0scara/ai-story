import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, fileContent } from './api'
import { Status } from './app'

type Chapter={title:string;body:string}

export function ImportWork(){
  const [title,setTitle]=useState('')
  const [chapters,setChapters]=useState<Chapter[]>([])
  const [notes,setNotes]=useState<string[]>([])
  const request=useRef<{title:string;key:string}|null>(null)
  const [source,setSource]=useState<File|null>(null)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const navigate=useNavigate()
  async function preview(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    if(!source)return
    const format=source.name.split('.').at(-1)?.toLowerCase()
    if(!format||!['txt','md','docx'].includes(format)||source.size>4_200_000){
      setError('请选择不超过 4.2 MB 的 TXT、Markdown 或 DOCX 文件');return
    }
    setError('');setBusy(true);setChapters([]);setNotes([]);request.current=null
    try{
      const output=await api<{chapters:Chapter[];title?:string;notes?:string[]}>('/projects/import-preview',{format,content:await fileContent(source)})
      setChapters(output.chapters);setNotes(output.notes??[])
      setTitle(output.title??source.name.replace(/\.[^.]+$/,'').slice(0,120))
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function load(event:FormEvent<HTMLFormElement>){
    event.preventDefault();setError('');setBusy(true)
    if(request.current?.title!==title)request.current={title,key:crypto.randomUUID()}
    try{
      const project=await api<{id:string}>('/projects/import',{title,chapters,request_key:request.current.key})
      navigate('/works/'+project.id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <main className="page">
    <header className="page-title"><div><h1>导入本地稿件</h1><Link className="text-link" to="/">作品书架</Link></div></header>
    <form className="form compose" onSubmit={event=>void preview(event)}>
      <label>本地文件<input type="file" required disabled={busy} accept=".txt,.md,.docx" onChange={event=>{
        setSource(event.target.files?.[0]??null);setChapters([]);setNotes([]);request.current=null
      }}/></label>
      <button className="primary" disabled={busy||!source}>预览章节拆分</button>
    </form>
    {error&&<Status error={error}/>}
    {!!chapters.length&&<form className="form compose" onSubmit={event=>void load(event)}>
      <label>新作品名称<input required maxLength={120} value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <h2>{chapters.length} 章</h2>
      {notes.map(note=><p role="status" key={note}>{note}</p>)}
      {chapters.map((chapter,index)=><details className="history-row" key={index}>
        <summary>{index+1}　{chapter.title}　<small>{[...chapter.body].length} 字符</small></summary>
        <p className="plain">{chapter.body.slice(0,500)}</p>
      </details>)}
      <button className="primary" disabled={busy}>确认导入为新作品</button>
    </form>}
  </main>
}
