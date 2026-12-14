import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, time, useLoad } from './api'
import type { AssetChoice } from './api'
import { Status } from './app'

type Content = Pick<AssetChoice,'name'|'description'|'role'|'scope'> & {
  source:string; license:string; template:string; resources:Record<string,string>
}
type Asset = Content & AssetChoice & {variables:string[]}
const fields = [
  ['description', '用途说明', 500], ['source','来源',500], ['license','许可',200], ['scope','适用范围',500],
] as const

function Subnav() {
  return <nav className="actions" aria-label="知识库功能">
    <Link className="text-link" to="/knowledge">旧版资产</Link>
    <Link className="text-link" to="/knowledge/assets">Prompt 与 Skill</Link>
    <Link className="text-link" to="/knowledge/experiments">写作实验</Link>
  </nav>
}

export function Assets() {
  const {assetId} = useParams()
  const catalog = useLoad<AssetChoice[]>('/knowledge/assets')
  const [creating, setCreating] = useState<'prompt'|'skill'|null>(null)
  const navigate = useNavigate()
  return <main className="page">
    <header className="page-title"><div><h1>Prompt 与 Skill</h1><Subnav/></div>
      <div className="actions"><button onClick={() => setCreating('prompt')}>新建 Prompt</button>
        <button onClick={() => setCreating('skill')}>导入 SKILL.md</button></div>
    </header>
    {creating ? <AssetForm key={creating} importing={creating === 'skill'} onCancel={() => setCreating(null)}
      onSaved={id => {setCreating(null); catalog.refresh(); navigate('/knowledge/assets/'+id)}}/> :
      assetId ? <AssetDetail key={assetId} id={assetId} changed={catalog.refresh}/> : null}
    {catalog.error && <Status error={catalog.error}/>}
    {!catalog.data?.length && !creating && !assetId && <Status>暂无写作资产</Status>}
    <div className="item-list">{catalog.data?.map(asset => <Link className="item" key={asset.id} to={'/knowledge/assets/'+asset.id}
      onClick={() => setCreating(null)}><strong>{asset.name}</strong><small>{asset.kind === 'skill' ? 'Skill' : 'Prompt'} · V{asset.revision} · {asset.enabled ? '已启用' : '已停用'}</small></Link>)}</div>
  </main>
}

function AssetForm({existing, importing, onSaved, onCancel}:{
  existing?:Asset; importing?:boolean; onSaved:(id:string)=>void; onCancel:()=>void
}) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [markdown, setMarkdown] = useState('')
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const value = (key:string) => String(data.get(key) ?? '')
    let resources:Record<string,string>
    try { resources = JSON.parse(value('resources') || '{}') }
    catch { setError('资源须使用 JSON 对象，键为相对文件名，值为文本。'); return }
    setBusy(true); setError('')
    try {
      const common = {source:value('source'), license:value('license'), scope:value('scope'), role:value('role'), resources}
      const content = {...common,name:value('name'),description:value('description'),template:value('template')}
      if (existing) {
        await api('/knowledge/assets/'+existing.id,{base:existing.revision,content},'PUT')
        onSaved(existing.id)
      } else {
        const result = await api<{id:string}>('/knowledge/assets/'+(importing?'skills':'prompts'),
          importing?{...common,markdown}:content)
        onSaved(result.id)
      }
    } catch (e) {setError((e as Error).message)}
    finally {setBusy(false)}
  }
  return <form className="form compose" onSubmit={save}>
    {importing ? <>
      <label>选择 SKILL.md<input type="file" accept=".md,text/markdown" onChange={async e => {
        const file=e.target.files?.[0]
        if (!file) return
        if (file.size>60000) { setError('SKILL.md 文件过大'); return }
        try {setMarkdown(await file.text()); setError('')} catch {setError('无法读取此文件')}
      }}/></label>
      <label>SKILL.md 内容<textarea required rows={8} value={markdown} maxLength={15000} onChange={e => setMarkdown(e.target.value)}/></label>
    </> : <label>名称<input name="name" required maxLength={100} defaultValue={existing?.name}/></label>}
    {fields.filter(([key]) => !importing || key !== 'description').map(([key,label,maxLength]) =>
      <label key={key}>{label}<input name={key} required maxLength={maxLength} defaultValue={existing?.[key]}/></label>)}
    <label>适用角色<select name="role" defaultValue={existing?.role ?? '通用'}>{['通用','主笔','策划','审稿','记忆'].map(role => <option key={role}>{role}</option>)}</select></label>
    {!importing && <label>模板<textarea name="template" required rows={6} maxLength={12000} defaultValue={existing?.template}/></label>}
    <small>可用变量 {'{{input}}'}、{'{{context}}'}、{'{{target}}'}、{'{{rubric}}'}。单段改写提供前两项。</small>
    <label>声明性文本资源（可选）<textarea name="resources" rows={2} placeholder='{"references/style.md":"写作参考"}'
      defaultValue={existing && Object.keys(existing.resources).length ? JSON.stringify(existing.resources,null,2) : ''}/></label>
    <div className="actions"><button className="primary" disabled={busy}>{existing?'保存新版本':importing?'导入 Skill':'保存 Prompt'}</button>
      <button type="button" onClick={onCancel}>取消</button></div>
    {error && <Status error={error}/>}
  </form>
}

function AssetDetail({id,changed}:{id:string;changed:()=>void}) {
  const info=useLoad<{current:Asset;versions:{revision:number;name:string;created:string}[]}>('/knowledge/assets/'+id)
  const [editing,setEditing]=useState(false)
  const [inspected,setInspected]=useState<Asset|null>(null)
  const [preview,setPreview]=useState<string|null>(null)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  if(!info.data) return <Status error={info.error}/>
  const current=info.data.current
  const version=inspected??current
  async function run(action:()=>Promise<void>) {
    setBusy(true);setError('')
    try{await action()}catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  function state(revision:number, enabled?:boolean) {
    void run(async()=> {
      await api('/knowledge/assets/'+id+'/state',{base:current.revision,revision,enabled,expected_enabled:!!current.enabled})
      setInspected(null);setPreview(null);info.refresh();changed()
    })
  }
  return <section className="panel">
    <div className="section-heading"><h2>{version.name} V{version.revision}</h2>
      <div className="actions"><button disabled={busy} onClick={()=>setEditing(!editing)}>编辑新版本</button>
        <button disabled={busy} onClick={()=>state(current.revision,!current.enabled)}>{current.enabled?'停用':'启用'}</button></div>
    </div>
    {editing ? <AssetForm existing={current} onSaved={()=>{setEditing(false);setInspected(null);info.refresh();changed()}} onCancel={()=>setEditing(false)}/> :
      <>
        <p>{version.description}</p><p className="muted">{version.role} · {version.scope} · {version.license} · {version.source}</p>
        <pre className="plain">{version.template}</pre>
        {Object.entries(version.resources).map(([path,text])=><details key={path}><summary>{path}</summary><pre className="plain">{text}</pre></details>)}
        <details className="task-section"><summary>变量预览</summary><form className="form" onSubmit={e=>{
          e.preventDefault()
          const data=new FormData(e.currentTarget)
          void run(async()=>setPreview((await api<{rendered:string}>(`/knowledge/assets/${id}/versions/${version.revision}/preview`,
            Object.fromEntries(version.variables.map(key=>[key,data.get(key)])))).rendered))
        }}>
          {version.variables.map(key=><label key={key}>{key}<textarea name={key} rows={2} required maxLength={8000}/></label>)}
          <button disabled={busy}>渲染预览</button>
          {preview!==null&&<pre className="plain">{preview}</pre>}
        </form></details>
        <div className="task-section"><h3>版本历史</h3>
          <div className="actions">{info.data.versions.map(v=><button disabled={busy} key={v.revision} onClick={()=>void run(async()=>{
            setInspected(await api<Asset>(`/knowledge/assets/${id}/versions/${v.revision}`));setPreview(null)
          })}>V{v.revision} · {time(v.created)}</button>)}</div>
          {version.revision!==current.revision&&<button disabled={busy} onClick={()=>state(version.revision)}>恢复此版本</button>}
        </div>
      </>}
    {error&&<Status error={error}/>}
  </section>
}
