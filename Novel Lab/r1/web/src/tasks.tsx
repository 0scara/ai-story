import { Metrics } from './style-baseline'
import { useEffect, useState } from 'react'
import { Link, NavLink, useParams } from 'react-router-dom'
import { ArrowRight, ClipboardList, GitCompare, Sparkles } from 'lucide-react'
import { diffChars } from 'diff'
import { api, subscribe, time, useLoad } from './api'
import type { Task, TaskEvent, TaskRow, TaskState } from './api'
import { Status } from './app'
import { CreativeList } from './creative'
import type { CreativeRow } from './creative'

const states: Record<TaskState, string> = {
  plan: '计划待确认', queued: '排队中', running: '运行中', pausing: '正在暂停', paused: '已暂停',
  review: '提案待审批', done: '已完成', failed: '失败', cancelled: '已取消',
}

function State({ state }: {state: TaskState}) {
  return <span className={`state state-${state}`}><span aria-hidden="true"/> {states[state]}</span>
}

export function Tasks() {
  const {taskId} = useParams()
  const list = useLoad<TaskRow[]>('/tasks')
  const creative = useLoad<CreativeRow[]>('/creative')
  const {refresh} = list
  useEffect(() => {
    refresh()
    const interval = setInterval(refresh, 4500)
    return () => clearInterval(interval)
  }, [taskId, refresh])
  return <main className="page">
    <header className="page-title"><div><h1>创作任务</h1><p>确认计划、跟踪执行记录和审批提案。</p></div><Link className="text-link" to="/tasks/research">研究任务</Link></header>
    <div className="task-layout">
      <aside className="task-list" aria-label="任务列表">
        {!list.data && <Status error={list.error}/>}
        {list.data?.length === 0 && <p className="muted">暂无任务</p>}
        {list.data?.map(task => <NavLink to={`/tasks/${task.id}`} key={task.id}>
          <strong>{task.chapter_title}</strong><small>{task.project_title}</small><State state={task.state}/>
        </NavLink>)}
      </aside>
      {taskId ? <TaskDetail key={taskId} id={taskId} updateList={refresh}/> :
        <section className="empty"><ClipboardList size={26}/><h2>从章节发起改写</h2>
          <Link className="text-link" to="/">打开作品 <ArrowRight size={15}/></Link></section>}
    </div>
    {!!creative.data?.length&&<section className="task-section"><h2>创意、章纲与初稿</h2><CreativeList list={creative.data}/></section>}
  </main>
}

function TaskDetail({ id, updateList }: { id: string; updateList: () => void }) {
  const task = useLoad<Task>(`/tasks/${id}`)
  const {refresh} = task
  const [events, setEvents] = useState<TaskEvent[]>([])
  const [linkError, setLinkError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [inline, setInline] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let cursor = 0
    let timer: number | undefined
    async function connect() {
      try {
        await subscribe(id, cursor, controller.signal, ev => {
          cursor = ev.id
          setLinkError('')
          setEvents(rows => [...rows, ev])
          refresh(); updateList()
        })
      } catch {
        if (!controller.signal.aborted) setLinkError('事件连接中断，正在重连…')
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void connect(), 1500)
    }
    void connect()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [id, refresh, updateList])
  async function submit(path: string, data: unknown) {
    setBusy(true); setError('')
    try { await api(`/tasks/${id}/${path}`, data); refresh(); updateList() }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  if (!task.data) return <Status error={task.error}/>
  const t = task.data, plan = t.snapshot, model = plan.model, proposal = t.proposal
  const canCancel = ['plan','queued','running','paused','pausing','review'].includes(t.state)
  return <section className="task-detail">
    <div className="task-heading"><div><h2>{t.repair?'审稿定向修订':'单段改写'}</h2><p>{t.project_title} / {t.chapter_title} / 第 {plan.paragraph + 1} 段</p></div><State state={t.state}/></div>
    {error && <Status error={error}/>}
    {t.error && <Status error={t.error}/>}
    <div className="actions">
      {t.state === 'plan' && <button className="ai" disabled={busy} onClick={() => void submit('actions',{action:'confirm'})}><Sparkles size={16}/>确认并排队</button>}
      {['queued','running'].includes(t.state) && <button disabled={busy} onClick={() => void submit('actions',{action:'pause'})}>暂停</button>}
      {t.state === 'paused' && <button className="primary" disabled={busy} onClick={() => void submit('actions',{action:'resume'})}>恢复</button>}
      {canCancel && <button disabled={busy} onClick={() => {
        if (window.confirm('取消此任务的后续执行？现有正文和已生成的产物会保留。')) void submit('actions',{action:'cancel'})
      }}>取消任务</button>}
      <Link className="text-link" to={`/works/${t.project_id}/${t.chapter_id}`}>打开章节 <ArrowRight size={15}/></Link>
    </div>
    <section className="task-section">
      <h3>执行计划</h3>
      {t.repair&&<p>本审稿链第 {t.repair.round} / 2 轮。采纳后自动复审新工作稿。</p>}
      {t.repair?.post_audit_id&&<Link className="text-link" to={'/tasks/creative/'+t.repair.post_audit_id}>查看自动复审任务</Link>}
      <p className="plain">{plan.instruction}</p>
      <dl className="facts">
        <div><dt>模型</dt><dd>{model.model}</dd></div>
        <div><dt>调用次数</dt><dd>{t.attempts} / {t.max_attempts}</dd></div>
        <div><dt>输入估算 / 输出上限</dt><dd>{plan.estimated_input} / {model.max_output} Token</dd></div>
        <div><dt>权限</dt><dd>{model.provider === 'ollama' ? '本机 Ollama 模型' : '本机兼容地址，由用户确认服务不转发'}，人工审批后写入</dd></div>
      </dl>
      <details><summary>版本及发送内容</summary>
        {plan.style_baseline&&<p>表达基准 {plan.style_baseline.title} V{plan.style_baseline.revision}</p>}
        {plan.author_profile&&<p>作者偏好 V{plan.author_profile.revision}</p>}
        {plan.asset && <p>写作资产 {plan.asset.name} V{plan.asset.revision}</p>}
        <p className="muted">设定 V{plan.project_revision} · {plan.prompt_version} · 正文基准 {t.base_id}</p>
        <p className="plain">{plan.messages[0].content}</p><pre className="plain">{JSON.stringify(JSON.parse(plan.messages[1].content), null, 2)}</pre>
      </details>
    </section>
    {proposal && <section className="task-section">
      <div className="section-heading"><h3>编辑提案</h3><button onClick={() => setInline(!inline)}><GitCompare size={15}/>{inline ? '并排对比' : '行内差异'}</button></div>
      {inline ? <div className="diff inline plain">{diffChars(proposal.original, proposal.replacement).map((part, i) =>
        part.added ? <ins key={i}>{part.value}</ins> : part.removed ? <del key={i}>{part.value}</del> : <span key={i}>{part.value}</span>)}</div>
        : <div className="compare"><div><h4>原文</h4><p className="diff before">{proposal.original}</p></div>
          <div><h4>修改稿</h4><p className="diff after">{proposal.replacement}</p></div></div>}
      {t.style_comparison&&<details><summary>文风统计对比</summary>
        <div className="compare"><div><h4>原文</h4><Metrics value={t.style_comparison.original}/></div>
          <div><h4>修改稿</h4><Metrics value={t.style_comparison.replacement}/></div></div>
      </details>}
      <p className="plain">{proposal.reason}</p>
      <p className="muted">{proposal.model_result.model}　{(proposal.model_result.elapsed_ms/1000).toFixed(1)} 秒　
        输入 {proposal.model_result.input_tokens ?? '未知'} / 输出 {proposal.model_result.output_tokens ?? '未知'} Token</p>
      {t.state === 'review' ? <div className="actions">
        <button disabled={busy} onClick={() => void submit('decision',{accept:false})}>拒绝</button>
        <button disabled={busy} className="primary" onClick={() => void submit('decision',{accept:true})}>采纳并保存新版本</button>
      </div> : <p className="muted">{proposal.state === 'accepted' ? '已采纳' : proposal.state === 'rejected' ? '已拒绝' : '待处理产物'}</p>}
    </section>}
    <section className="task-section">
      <h3>运行事件</h3>
      {linkError && <Status>{linkError}</Status>}
      {events.length === 0 && <Status>正在读取执行记录…</Status>}
      <ol className="timeline">{events.map(ev => <li key={ev.id}><time>{time(ev.created)}</time><span>{ev.message}</span></li>)}</ol>
    </section>
  </section>
}
