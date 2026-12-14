import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, fileContent, imageContent, time, useLoad } from './api'
import { Status } from './app'

type Cover={revision:number;width:number;height:number;created:string}

export function Covers({project}:{project:string}){
  const path='/projects/'+project+'/covers'
  const list=useLoad<{selected:number|null;versions:Cover[]}>(path)
  const [file,setFile]=useState<File|null>(null)
  const [preview,setPreview]=useState<number|null>(null)
  const [url,setUrl]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const current=preview??list.data?.selected??null
  useEffect(()=>{
    setUrl('')
    if(current===null)return
    let active=true,source:string|undefined
    imageContent(path+'/'+current+'/image').then(image=>{
      if(active){source=URL.createObjectURL(image);setUrl(source)}
    }).catch(err=>{if(active)setError((err as Error).message)})
    return()=>{active=false;if(source)URL.revokeObjectURL(source)}
  },[current,path])
  async function run(action:()=>Promise<void>){
    setBusy(true);setError('')
    try{await action();list.refresh()}catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  async function upload(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    if(!file||file.size>5_200_000){setError('请选择不超过 5.2 MB 的 PNG 或 JPEG 封面');return}
    await run(async()=>{
      const result=await api<{revision:number}>(path,{content:await fileContent(file)})
      setPreview(result.revision)
    })
  }
  function select(revision:number|null){
    void run(async()=>{await api(path+'/selection',{revision},'PUT');setPreview(revision)})
  }
  return <section className="panel task-section">
    <h2>正式封面</h2>
    <form className="form" onSubmit={event=>void upload(event)}>
      <label>本地封面文件<input type="file" accept="image/png,image/jpeg" required
        onChange={event=>setFile(event.target.files?.[0]??null)}/></label>
      <button disabled={busy||!file}>上传并预览封面</button>
    </form>
    {!list.data&&<Status error={list.error}/>}
    {list.data?.versions.map(cover=><button className="version" type="button" key={cover.revision}
      onClick={()=>setPreview(cover.revision)} aria-pressed={current===cover.revision}>
      <span>V{cover.revision}{list.data?.selected===cover.revision?' · 正式封面':''}</span>
      <small>{cover.width} × {cover.height} · {time(cover.created)}</small>
    </button>)}
    {url&&<div className="form"><img className="cover-preview" src={url} alt={'封面预览 V'+current}/>
      <div className="actions">
        {list.data?.selected!==current&&<button className="primary" disabled={busy} onClick={()=>select(current)}>设为正式封面</button>}
        {list.data?.selected&&<button disabled={busy} onClick={()=>select(null)}>取消当前选择</button>}
      </div>
    </div>}
    {error&&<Status error={error}/>}
  </section>
}
