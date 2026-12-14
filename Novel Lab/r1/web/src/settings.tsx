import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Database, FlaskConical, FolderInput, LibraryBig, Plug } from 'lucide-react'
import { api, time, useLoad } from './api'
import type { Legacy, Probe, Profile } from './api'
import { Status } from './app'

const defaults: Profile = { provider:'ollama', url:'http://127.0.0.1:11434', model:'', context:8192, max_output:640, timeout:120, local_server_confirmed:false }

export function Settings() {
  const settings = useLoad<{profile:Profile|null; probe:{config:Profile; result:Probe; created:string}|null}>('/models/profile')
  return <main className="page"><header className="page-title"><div><h1>设置</h1><p>模型连接与写作任务参数</p></div></header>
    {settings.data ? <ModelForm initial={settings.data.profile ?? defaults} savedProbe={settings.data.probe}/> : <Status error={settings.error}/>}
    <ModelBindings/>
  </main>
}

function ModelForm({ initial, savedProbe }: { initial:Profile; savedProbe:{config:Profile; result:Probe; created:string}|null }) {
  const [profile, setProfile] = useState(initial)
  const [models, setModels] = useState<{id:string; declared_context?:number}[]>([])
  const [probe, setProbe] = useState(savedProbe)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const put = <K extends keyof Profile>(key:K, value:Profile[K]) => setProfile(p => ({...p,[key]:value}))
  async function perform(kind:'discover'|'probe'|'save') {
    setError(''); setStatus(''); setBusy(true)
    try {
      if (kind === 'discover') {
        const query = new URLSearchParams({provider: profile.provider,url:profile.url})
        const result = await api<{models:typeof models; elapsed_ms:number}>(`/models/discover?${query}`)
        setModels(result.models); setStatus(`发现 ${result.models.length} 个本机模型，用时 ${result.elapsed_ms} 毫秒`)
      } else if (kind === 'probe') {
        const result = await api<Probe>('/models/probe', profile)
        setProbe({config:profile, result, created:new Date().toISOString()})
      } else {
        const stored = await api<Profile>('/models/profile',profile,'PUT')
        setProfile(stored); setStatus('写作模型已保存。新计划会使用此配置。')
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  return <section className="panel settings-panel">
    <div className="section-heading"><h2><Plug size={18}/>本机写作模型</h2></div>
    <form className="form" onSubmit={(e:FormEvent) => { e.preventDefault(); void perform('save') }}>
      <div className="field-grid">
        <label>服务类型<select value={profile.provider} onChange={e => {
          const provider = e.target.value as Profile['provider']
          setProfile(p => ({...p,provider,url:provider === 'ollama' ? defaults.url : 'http://127.0.0.1:8080',model:'',local_server_confirmed:false}))
          setModels([])
        }}><option value="ollama">Ollama</option><option value="openai">OpenAI 兼容本机服务（含 MLX LM）</option></select></label>
        <label>本机地址<input value={profile.url} onChange={e => put('url',e.target.value)} required/></label>
      </div>
      {profile.provider === 'openai' && <label className="checkbox">
        <input type="checkbox" checked={profile.local_server_confirmed} onChange={e => put('local_server_confirmed',e.target.checked)} required/>
        我确认这个兼容服务在本机推理，且不会把输入转发到云端。
      </label>}
      <label>模型标识<input value={profile.model} list="model-list" onChange={e => put('model',e.target.value)} required maxLength={160}/></label>
      <datalist id="model-list">{models.map(m => <option key={m.id} value={m.id}>{m.declared_context ? `服务声明 ${m.declared_context} Token` : ''}</option>)}</datalist>
      {!!models.length && <label>已发现模型<select value={models.some(m => m.id === profile.model) ? profile.model : ''} onChange={e => put('model',e.target.value)}>
        <option value="">选择本机模型</option>{models.map(m => <option key={m.id} value={m.id}>{m.id}</option>)}
      </select></label>}
      <div className="field-grid three">
        <label>上下文预算<input type="number" min={1024} max={65536} value={profile.context} onChange={e => put('context',e.target.valueAsNumber)}/></label>
        <label>输出上限<input type="number" min={64} max={4096} value={profile.max_output} onChange={e => put('max_output',e.target.valueAsNumber)}/></label>
        <label>超时（秒）<input type="number" min={5} max={300} value={profile.timeout} onChange={e => put('timeout',e.target.valueAsNumber)}/></label>
      </div>
      <div className="actions">
        <button type="button" disabled={busy || !profile.url} onClick={() => void perform('discover')}>发现模型</button>
        <button type="button" disabled={busy || !profile.model || (profile.provider === 'openai' && !profile.local_server_confirmed)} onClick={() => void perform('probe')}><FlaskConical size={16}/>实测生成</button>
        <button className="primary" disabled={busy}>保存模型</button>
      </div>
      {busy && <Status>正在请求本机服务…</Status>}
      {status && <p role="status">{status}</p>}
      {error && <Status error={error}/>}
    </form>
    {probe && <div className="task-section"><h3>最近一次探测</h3>
      <p>{probe.config.model} · {time(probe.created)}</p>
      {probe.result.error ? <Status error={probe.result.error}/> : <p>文本生成通过 · 结构化输出{probe.result.structured_output ? '通过' : '未通过'} · {probe.result.elapsed_ms} 毫秒</p>}
      <p className="muted">流式输出与有效上下文尚未实测。</p>
    </div>}
  </section>
}

export function Knowledge() {
  const source = useLoad<Legacy>('/knowledge/legacy')
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function copyDraft(id:number, revision:number) {
    setError(''); setBusy(true)
    try {
      const project = await api<{id:string}>('/knowledge/legacy/import',{id,revision})
      navigate(`/works/${project.id}`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  return <main className="page">
    <header className="page-title"><div><h1>知识库</h1><nav className="actions" aria-label="知识库功能"><Link className="text-link" to="/knowledge/assets">Prompt 与 Skill</Link><Link className="text-link" to="/knowledge/experiments">写作实验</Link><Link className="text-link" to="/knowledge/corpus">拆书工作台</Link><Link className="text-link" to="/knowledge/author">作者写作偏好</Link></nav></div><LibraryBig className="muted" size={23}/></header>
    {!source.data ? <Status error={source.error}/> : !source.data.available ? <section className="empty"><Database size={24}/><h2>未找到旧版数据库</h2></section> :
      <>
        <dl className="facts asset-counts">
          <div><dt>在库语料</dt><dd>{source.data.corpus?.toLocaleString('zh-CN')}</dd></div>
          <div><dt>已审核知识</dt><dd>{source.data.methods}</dd></div>
          <div><dt>模型评测</dt><dd>{source.data.benchmarks}</dd></div>
        </dl>
        <h2>旧版草稿</h2>
        {error && <Status error={error}/>}
        {!source.data.drafts.length && <Status>暂无可复制的草稿</Status>}
        {source.data.drafts.map(draft => <div className="item" key={draft.id}>
          <span className="item-icon"><FolderInput size={20}/></span>
          <span><strong>{draft.title}</strong><small>修订 {draft.revision}　{draft.characters} 字符</small></span>
          <button className="push" disabled={busy} onClick={() => void copyDraft(draft.id,draft.revision)}>复制为作品</button>
        </div>)}
      </>}
  </main>
}

export function ModelBindings({project}:{project?:string}) {
  const bindings=useLoad<{role:string;config:Profile}[]>('/models/bindings'+(project?'?project_id='+project:''))
  const fallback=useLoad<{profile:Profile|null}>('/models/profile')
  const [role,setRole]=useState('主笔')
  const [error,setError]=useState('')
  const [status,setStatus]=useState('')
  const [busy,setBusy]=useState(false)
  const selected=bindings.data?.find(row=>row.role===role)
  const base=selected?.config??fallback.data?.profile??defaults
  async function save(model:string|null) {
    setBusy(true);setStatus('');setError('')
    try {
      await api('/models/bindings',{role,project_id:project??null,config:model?{...base,model}:null},'PUT')
      bindings.refresh()
      setStatus(model?'角色模型已保存':'已恢复继承')
    } catch(e) {setError((e as Error).message)}
    finally {setBusy(false)}
  }
  return <section className="panel task-section">
    <h2>{project?'作品角色模型':'全局角色模型'}</h2>
    <p className="muted">{project?'作品绑定优先，其次使用全局角色和默认模型。':'新任务优先使用角色绑定，已保存的任务保留原配置。'}</p>
    <form className="form" onSubmit={event=>{
      event.preventDefault()
      void save(String(new FormData(event.currentTarget).get('model')??'').trim())
    }}>
      <label>角色<select aria-label="角色" value={role} onChange={e=>{setRole(e.target.value);setStatus('');setError('')}}>
        {['主笔','策划','审稿','记忆'].map(value=><option key={value}>{value}</option>)}</select></label>
      <label>角色模型标识<input key={role+':'+(selected?.config.model??'')} name="model" required maxLength={160}
        defaultValue={selected?.config.model??''} placeholder={base.model||'输入已安装模型标识'}/></label>
      <small>连接配置 {base.url}</small>
      <div className="actions"><button className="primary" disabled={busy||!bindings.data}>保存角色绑定</button>
        {selected&&<button type="button" disabled={busy} onClick={()=>void save(null)}>恢复继承</button>}</div>
    </form>
    {status&&<p role="status">{status}</p>}{(error||bindings.error)&&<Status error={error||bindings.error}/>}
  </section>
}
