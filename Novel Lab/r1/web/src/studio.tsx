import { StyleBaseline } from './style-baseline'
import { ReaderFeedback } from './feedback'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, NavLink, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, BookOpen, Clock3, Plus, Sparkles } from 'lucide-react'
import { EditorContent, useEditor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { api, time, useLoad } from './api'
import type { Project, ProjectState, ProjectVersion, Chapter, ChapterDetail, Version, AssetChoice } from './api'
import { Status } from './app'
import { ChapterPublication, ProjectPublication } from './publication'
import { ModelBindings } from './settings'
import { RollingPlan } from './rolling'
import { AuthorProfile } from './author'

const prose = StarterKit.configure({
  blockquote: false, bold: false, bulletList: false, code: false, codeBlock: false, dropcursor: false,
  gapcursor: false, hardBreak: false, heading: false, horizontalRule: false, italic: false, link: false,
  listItem: false, listKeymap: false, orderedList: false, strike: false, underline: false, trailingNode: false,
})
const sourceLabels: Record<string, string> = { manual: '人工编辑', proposal: '采纳提案', restore: '恢复历史', legacy: '旧版导入' }

export function Shelf() {
  const [state,setState]=useState<ProjectState>('active')
  const shelf = useLoad<Project[]>('/projects?state='+state)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError(''); setBusy(true)
    try {
      const project = await api<{id: string}>('/projects', { title: form.get('title'), brief: form.get('brief') })
      navigate(`/works/${project.id}`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  return <main className="page">
    <header className="page-title"><div><h1>作品</h1><p>继续写作、查看章节与历史版本。</p></div>
      <div className="actions"><Link className="text-link" to="/works/import">导入本地稿件</Link>
        <button className="primary" onClick={() => {setState('active');setCreating(!creating)}}><Plus size={16}/>新建作品</button></div>
    </header>
    <div className="actions shelf-filter" aria-label="作品状态">
      {([['active','创作中'],['archived','已归档'],['trashed','回收站']] as const).map(([value,label])=>
        <button key={value} type="button" aria-pressed={state===value} onClick={()=>{setCreating(false);setState(value)}}>{label}</button>)}
    </div>
    {creating && <form className="form compose" onSubmit={create}>
      <label>书名<input name="title" required maxLength={120} autoFocus/></label>
      <label>作品设定<textarea name="brief" maxLength={8000} rows={3}/></label>
      {error && <Status error={error}/>}
      <button className="primary" disabled={busy}>创建并打开</button>
    </form>}
    {!shelf.data ? <Status error={shelf.error}/> : shelf.data.length ? <div className="item-list">
      {shelf.data.map(work => <Link key={work.id} className="item" to={`/works/${work.id}`}>
        <span className="item-icon"><BookOpen size={20}/></span>
        <span><strong>{work.title}</strong><small>{work.chapter_count} 章　{work.characters.toLocaleString('zh-CN')} 字符</small></span>
        <small className="push">{time(work.updated)}</small><ArrowRight size={17} className="row-arrow"/>
      </Link>)}
    </div> : !creating && <section className="empty"><BookOpen size={26}/><h2>{state==='active'?'书架还是空的':state==='archived'?'暂无归档作品':'回收站为空'}</h2>
      {state==='active'&&<><p>新建作品，或从知识库复制旧版草稿。</p><Link className="text-link" to="/knowledge">查看旧版资产 <ArrowRight size={15}/></Link></>}
    </section>}
  </main>
}

export function Work({ review=false, facts=false, planning=false, feedback=false }:{review?:boolean;facts?:boolean;planning?:boolean;feedback?:boolean}) {
  const { projectId = '', chapterId } = useParams()
  const projects = useLoad<Project>(`/projects/${projectId}`)
  const chapters = useLoad<Chapter[]>(`/projects/${projectId}/chapters`)
  const project = projects.data
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const title = new FormData(event.currentTarget).get('title')
    setError(''); setBusy(true)
    try {
      const res = await api<{id:string}>(`/projects/${projectId}/chapters`, { title })
      setAdding(false); chapters.refresh(); projects.refresh()
      navigate(`/works/${projectId}/${res.id}`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  if (!project) return <main className="page"><Status error={projects.error ?? (projects.data ? '作品不存在' : undefined)}/></main>
  return <div className="workspace">
    <aside className="sidebar">
      <Link className="text-link muted" to="/"><ArrowLeft size={15}/>作品书架</Link>
      <h2>{project.title}</h2>
      <NavLink className="side-link" to={`/works/${projectId}`} end>作品设定</NavLink>
      <NavLink className="side-link" to={`/works/${projectId}/facts`}>事实与成品</NavLink>
      <NavLink className="side-link" to={`/works/${projectId}/rolling`}>滚动规划</NavLink>
      <NavLink className="side-link" to={`/works/${projectId}/feedback`}>读者反馈</NavLink>
      <div className="side-heading"><span>章节目录</span><button title="添加章节" aria-label="添加章节" onClick={() => setAdding(!adding)}><Plus size={16}/></button></div>
      {adding && <form onSubmit={add} className="compact form">
        <input name="title" aria-label="章名" placeholder="章名" required maxLength={120} autoFocus/>
        <button disabled={busy}>添加章节</button>
      </form>}
      {error && <Status error={error}/>}
      {chapters.error && <Status error={chapters.error}/>}
      {chapters.data?.map(chapter => <NavLink key={chapter.id} className="side-link"
        to={`/works/${projectId}/${chapter.id}`}><small>{String(chapter.position).padStart(2,'0')}</small>{chapter.title}</NavLink>)}
    </aside>
    {feedback ? <ReaderFeedback key={projectId} project={projectId}/> : planning ? <RollingPlan project={projectId}/> : facts ? <ProjectPublication project={projectId}/> : chapterId ? (review ?
      (chapters.data?.some(ch => ch.id === chapterId) ? <ChapterPublication key={chapterId} id={chapterId} project={projectId}/> :
        <main className="page"><Status error={chapters.error??(chapters.data?'章节不属于这个作品':undefined)}/></main>) :
      <ChapterView key={chapterId} id={chapterId} projectId={projectId}/>) :
      <ProjectForm key={projectId} project={project} onSave={projects.refresh}/>}
  </div>
}

function ProjectForm({ project, onSave }: { project: Project; onSave: () => void }) {
  const navigate=useNavigate()
  const [copying,setCopying]=useState(false)
  const history = useLoad<ProjectVersion[]>(`/projects/${project.id}/history`)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      await api(`/projects/${project.id}`, { base: project.revision, title: form.get('title'), brief: form.get('brief') }, 'PUT')
      onSave(); history.refresh()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  async function move(state:ProjectState){
    if(state==='trashed'&&!window.confirm('将作品移到回收站？章节、合同和历史版本均可恢复。'))return
    setBusy(true);setError('')
    try{await api(`/projects/${project.id}/state`,{expected:project.state,state},'PUT');onSave()}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function clone(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const title=new FormData(e.currentTarget).get('copyTitle')
    setBusy(true);setError('')
    try{
      const work=await api<{id:string}>(`/projects/${project.id}/copy`,{title,request_key:crypto.randomUUID()})
      navigate('/works/'+work.id)
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <main className="detail page">
    <header className="page-title"><div><h1>作品设定</h1><p>当前设定版本 V{project.revision}</p></div></header>
    <form className="form compose" onSubmit={save}>
      <label>书名<input name="title" defaultValue={project.title} required maxLength={120}/></label>
      <label>作品设定<textarea name="brief" defaultValue={project.brief} rows={7} maxLength={8000}/></label>
      {error && <Status error={error}/>}
      <button className="primary" disabled={busy}>保存设定版本</button>
    </form>
    <section className="panel task-section"><h2>作品管理</h2>
      <p>{project.state==='active'?'创作中':project.state==='archived'?'已归档':'回收站'}</p>
      <div className="actions">
        {project.state==='active'&&<button disabled={busy} onClick={()=>void move('archived')}>归档作品</button>}
        {project.state!=='active'&&<button disabled={busy} onClick={()=>void move('active')}>恢复到书架</button>}
        {project.state!=='trashed'&&<>
          <button disabled={busy} onClick={()=>setCopying(!copying)}>复制工作稿</button>
          <button disabled={busy} onClick={()=>void move('trashed')}>移到回收站</button>
        </>}
      </div>
      {copying&&project.state!=='trashed'&&<form className="form" onSubmit={e=>void clone(e)}>
        <p>复制当前设定、合同与章节工作稿。</p>
        <label>副本名称<input name="copyTitle" required maxLength={120} defaultValue={(project.title+' 副本').slice(0,120)}/></label>
        <button className="primary" disabled={busy}>确认复制</button>
      </form>}
    </section>
    <h2>设定历史</h2>
    {history.error && <Status error={history.error}/>}
    {history.data?.map(v => <details key={v.revision} className="history-row"><summary>V{v.revision}　{v.title}　<small>{time(v.created)}</small></summary>
      <p className="plain">{v.brief || '未填写设定'}</p></details>)}
    <ModelBindings project={project.id}/>
    <StyleBaseline key={project.id} project={project.id}/>
    <AuthorProfile project={project.id}/>
  </main>
}

function ChapterView({ id, projectId }: { id: string; projectId: string }) {
  const res = useLoad<ChapterDetail>(`/chapters/${id}`)
  if (!res.data || res.data.project_id !== projectId) return <main className="page">
    <Status error={res.error ?? (res.data ? '章节不属于这个作品' : undefined)}/></main>
  return <ChapterEditor chapter={res.data} refresh={res.refresh}/>
}

function ChapterEditor({ chapter, refresh }: { chapter: ChapterDetail; refresh: () => void }) {
  const draftKey = `novel-r1-draft-${chapter.id}`
  const [cached] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(draftKey) || 'null') as {base: string; body: string} | null }
    catch { return null }
  })
  const [base, setBase] = useState(cached?.base ?? chapter.head_id)
  const [body, setBody] = useState(cached?.body ?? chapter.current.body)
  const [saved, setSaved] = useState(chapter.current.body)
  const [error, setError] = useState('')
  const [draftError, setDraftError] = useState('')
  const [busy, setBusy] = useState(false)
  const [blocked, setBlocked] = useState(base !== chapter.head_id)
  const [paragraph, setParagraph] = useState(0)
  const [assetId, setAssetId] = useState('')
  const choices = useLoad<AssetChoice[]>('/knowledge/assets')
  const [instruction, setInstruction] = useState('')
  const [preview, setPreview] = useState<Version | null>(null)
  const [focus, setFocus] = useState(false)
  const navigate = useNavigate()
  const isSaving = useRef(false)
  const dirty = body !== saved || blocked
  const editor = useEditor({
    extensions: [prose],
    content: cached ? {type: 'doc', content: cached.body.split('\n').map(line => ({
      type: 'paragraph', ...(line ? {content: [{type: 'text', text: line}]} : {}),
    }))} : chapter.current.document,
    editorProps: { attributes: { 'aria-label': '章节正文', 'role': 'textbox', 'aria-multiline': 'true' } },
    onUpdate: ({ editor }) => setBody(editor.getJSON().content?.map(node => node.content?.map(part => 'text' in part ? part.text ?? '' : '').join('') ?? '').join('\n') ?? ''),
  })

  useEffect(() => {
    try {
      if (dirty) sessionStorage.setItem(draftKey, JSON.stringify({base, body}))
      else sessionStorage.removeItem(draftKey)
      setDraftError('')
    } catch { setDraftError('浏览器草稿缓存不可用，请保存正文后再离开。') }
  }, [draftKey, base, body, dirty])

  async function save() {
    if (isSaving.current || !dirty || blocked || editor?.view.composing) return
    setError(''); isSaving.current = true; setBusy(true)
    try {
      const res = await api<{id: string}>(`/chapters/${chapter.id}`, {base, body}, 'PUT')
      setBase(res.id); setSaved(body); refresh()
    } catch (e) {
      setError((e as Error).message)
      if ((e as Error).message.includes('旧版本')) { setBlocked(true); refresh() }
    } finally { isSaving.current = false; setBusy(false) }
  }

  useEffect(() => {
    if (!dirty || blocked || error || busy) return
    const handle = window.setTimeout(() => void save(), 1250)
    return () => clearTimeout(handle)
  }, [dirty, blocked, error, busy, body, base])
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if (event.isComposing || editor?.view.composing) return
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
        event.preventDefault(); void save()
      }
      if (event.key === 'Escape') setFocus(false)
    }
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  })

  function replaceWithCurrent() {
    if (!window.confirm('放弃当前浏览器内的待同步草稿，并读取服务器版本？')) return
    setBlocked(false); setError(''); setBase(chapter.head_id)
    setBody(chapter.current.body); setSaved(chapter.current.body)
    editor?.commands.setContent(chapter.current.document, {emitUpdate:false})
  }
  async function plan(event: FormEvent) {
    event.preventDefault()
    setBusy(true); setError('')
    const selected = choices.data?.find(asset => asset.id === assetId)
    const promptAsset = selected ? {id:selected.id,revision:selected.revision} : null
    const fingerprint = JSON.stringify([base, paragraph, instruction, promptAsset])
    const key = draftKey + '-request'
    let requestKey = crypto.randomUUID()
    try {
      const previous = JSON.parse(sessionStorage.getItem(key) ?? 'null')
      if (previous?.fingerprint === fingerprint) requestKey = previous.requestKey
      sessionStorage.setItem(key, JSON.stringify({fingerprint, requestKey}))
    } catch { /* The request remains usable when storage is unavailable. */ }
    try {
      const result = await api<{id:string}>('/tasks', { chapter_id: chapter.id, base_id: base, paragraph,
        instruction, request_key: requestKey, prompt_asset:promptAsset })
      try { sessionStorage.removeItem(key) } catch { /* See above. */ }
      navigate(`/tasks/${result.id}`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  async function readHistory(version: string) {
    setError('')
    try { setPreview(await api<Version>(`/chapters/${chapter.id}/versions/${version}`)) }
    catch (e) { setError((e as Error).message) }
  }
  async function restore() {
    if (!preview || editor?.view.composing || !window.confirm('将这份历史正文恢复为新的版本？')) return
    setBusy(true); setError(''); editor?.setEditable(false)
    try {
      const result = await api<{id: string}>(`/chapters/${chapter.id}/restore`, { base, version: preview.id })
      setBase(result.id); setBody(preview.body); setSaved(preview.body)
      editor?.commands.setContent(preview.document, {emitUpdate:false})
      setPreview(null); refresh()
    } catch (e) { setError((e as Error).message) }
    finally { editor?.setEditable(true); setBusy(false) }
  }
  const paragraphs = body.split('\n')
  const ordinal = chapter.history.length - chapter.history.findIndex(v => v.id === base)

  return <main className={focus ? 'editor-layout focused' : 'editor-layout'}>
    <section className="editor-area">
      <header className="editor-toolbar"><span>正文 <span className="muted"> / {chapter.title}</span></span>
        <span className="toolbar-actions"><small>{busy ? '处理中' : dirty ? '待同步' : `已保存 V${Math.min(ordinal, chapter.history.length)}`}</small>
          <Link className="text-link" to={`/works/${chapter.project_id}/${chapter.id}/review`}>审稿与定稿</Link>
          <button onClick={() => setFocus(!focus)}>{focus ? '退出专注' : '专注'}</button>
          <button disabled={busy || !dirty || blocked} onClick={() => void save()}>保存</button></span>
      </header>
      <div className="paper">
        {error && <Status error={error}/>}
        {draftError && <Status error={draftError}/>}
        {blocked && <div className="notice">
          <p>服务器已有新版本。当前草稿仍在编辑区，可先复制保留。</p>
          <button onClick={replaceWithCurrent}>读取服务器版本</button>
          <Link className="text-link" to="/">返回作品书架</Link>
        </div>}
        <h1>{chapter.title}</h1><EditorContent editor={editor}/><p className="muted count">{[...body].length.toLocaleString('zh-CN')} 字符</p>
      </div>
    </section>
    {!focus && <aside className="inspector">
      <div className="inspector-title"><Sparkles size={17}/> AI 改写</div>
      <form className="form" onSubmit={plan}>
        <label>目标段落<select value={paragraph} onChange={e => setParagraph(Number(e.target.value))}>
          {paragraphs.map((p, index) => <option value={index} key={index} disabled={!p.trim()}>第 {index+1} 段　{p.slice(0,25)}</option>)}
        </select></label>
        <label>改写要求<textarea value={instruction} onChange={e => setInstruction(e.target.value)} required maxLength={1600} rows={3}/></label>
        {!!choices.data?.some(asset => asset.enabled && ['通用','主笔'].includes(asset.role)) && <label>写作资产
          <select value={assetId} onChange={e => setAssetId(e.target.value)}>
            <option value="">默认改写提示词</option>
            {choices.data.filter(asset => asset.enabled && ['通用','主笔'].includes(asset.role)).map(asset =>
              <option key={asset.id} value={asset.id}>{asset.name} V{asset.revision}</option>)}
          </select>
        </label>}
        {dirty && <small className="muted">保存正文后可创建改写计划。</small>}
        <button className="ai" disabled={dirty || busy || !paragraphs[paragraph]?.trim()}><Sparkles size={16}/>预览执行计划</button>
      </form>
      <div className="inspector-title history-title"><Clock3 size={17}/> 版本历史</div>
      {chapter.history.map((v, index) => <button className="version" key={v.id} type="button" onClick={() => void readHistory(v.id)}>
        <span>V{chapter.history.length-index}　{sourceLabels[v.source]}</span><small>{time(v.created)}</small>
      </button>)}
      {preview && <div className="history-preview">
        <strong>历史正文</strong><p className="plain">{preview.body || '空正文'}</p>
        <button onClick={() => void restore()} disabled={dirty || busy || preview.id === base}>恢复为新版本</button>
        <button onClick={() => setPreview(null)}>关闭预览</button>
      </div>}
    </aside>}
  </main>
}
