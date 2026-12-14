import { useCallback, useEffect, useState } from 'react'
import type { JSONContent } from '@tiptap/core'

export type ProjectState = "active" | "archived" | "trashed"
export type Project = { id: string; state: ProjectState; title: string; brief: string; revision: number; chapter_count: number; characters: number; updated: string }
export type ProjectVersion = Pick<Project, 'title' | 'brief' | 'revision'> & { created: string }
export type Chapter = { id: string; project_id: string; title: string; position: number; head_id: string }
export type Version = { id: string; parent_id: string | null; restored_from: string | null; source: string; created: string; body: string; document: JSONContent }
export type ChapterDetail = Chapter & { current: Version; history: Omit<Version, 'body' | 'document'>[] }
export type Legacy = { available: boolean; corpus?: number; methods?: number; benchmarks?: number; drafts: { id: number; title: string; revision: number; characters: number }[] }
export type Profile = { provider: 'ollama' | 'openai'; url: string; model: string; context: number; max_output: number; timeout: number; local_server_confirmed: boolean }
export type ModelResult = { model: string; elapsed_ms: number; input_tokens: number | null; output_tokens: number | null; trimmed_segments?:number }
export type Probe = Partial<ModelResult> & { error?: string; text_generation: boolean | null; structured_output: boolean | null; streaming: null; effective_context: null }
export type TaskState = 'plan' | 'queued' | 'running' | 'pausing' | 'paused' | 'review' | 'done' | 'failed' | 'cancelled'
export type TaskRow = { id: string; state: TaskState; updated: string; project_title: string; chapter_title: string }
export type StyleMetrics={characters:number;sentences:number;sentence_lengths:{short:number;medium:number;long:number};
  median_sentence:number;dialogue_percent:number;paragraphs:number;median_narrative_clause:number;punctuation:Record<string,number>}

export type Task = TaskRow & {
  style_comparison?:Record<"original"|"replacement",StyleMetrics>
  chapter_id: string; project_id: string; base_id: string; attempts: number; max_attempts: number; error: string | null
  snapshot: { paragraph: number; instruction: string; project_revision: number; prompt_version: string; style_baseline?:{title:string;revision:number}; estimated_input: number; author_profile?:{scope:string;revision:number}; asset?: {name:string;revision:number}; model: Profile; messages: { role: string; content: string }[] }
  repair?: {audit_id:string;issue_index:number;round:number;post_audit_id:string|null}
  proposal: { original: string; replacement: string; reason: string; state: string; result_id: string | null; model_result: ModelResult } | null
}
export type TaskEvent = { id: number; kind: string; message: string; created: string }

let token: Promise<string> | undefined
async function request(path: string, options?: RequestInit) {
  const getToken = async () => {
    const result = await fetch('/api/v1/session')
    if (!result.ok) throw new Error('无法建立本机会话')
    return (await result.json()).token as string
  }
  token ??= getToken().catch(error => { token = undefined; throw error })
  const send = async () => {
    const headers = new Headers(options?.headers)
    headers.set('X-Novel-Token', await token!)
    if (options?.body) headers.set('Content-Type', 'application/json')
    return fetch('/api/v1' + path, { ...options, headers })
  }
  let res = await send()
  if (res.status === 403) {
    token = getToken().catch(error => { token = undefined; throw error })
    res = await send()
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    throw new Error(data?.error?.message ?? `请求失败（${res.status}）`)
  }
  return res
}

export async function api<T>(path: string, data?: unknown, method = 'POST'): Promise<T> {
  const res = await request(path, data === undefined ? undefined : { method, body: JSON.stringify(data) })
  return res.json()
}

export function useLoad<T>(path: string) {
  const [value, setValue] = useState<{ path: string; data?: T; error?: string }>()
  const [round, setRound] = useState(0)
  const refresh = useCallback(() => setRound(count => count + 1), [])
  useEffect(() => {
    let active = true
    api<T>(path).then(data => {
      if (active) setValue({ path, data })
    }).catch(error => {
      if (active) setValue({ path, error: error.message })
    })
    return () => { active = false }
  }, [path, round])
  return { ...(value?.path === path ? value : undefined), refresh }
}

export async function subscribe(task: string, cursor: number, signal: AbortSignal, onEvent: (event: TaskEvent) => void) {
  const res = await request(`/tasks/${task}/events?after=${cursor}`, { signal, headers: { Accept: 'text/event-stream' } })
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    pending += value
    let end: number
    while ((end = pending.indexOf('\n\n')) >= 0) {
      const block = pending.slice(0, end)
      pending = pending.slice(end + 2)
      const data = block.split('\n').find(line => line.startsWith('data: '))
      if (data) onEvent(JSON.parse(data.slice(6)))
    }
  }
}

export const time = (iso: string) => new Date(iso).toLocaleString('zh-CN', {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
})

export type AssetRef = {id: string; revision: number}
export type AssetChoice = AssetRef & {name:string; description:string; kind:'prompt'|'skill'; enabled:number; role:string; scope:string}

export async function download(path:string, fallback:string) {
  const response=await request(path)
  const encoded=response.headers.get('Content-Disposition')?.split("filename*=UTF-8''")[1]
  const url=URL.createObjectURL(await response.blob())
  const anchor=document.createElement('a')
  anchor.href=url
  anchor.download=encoded?decodeURIComponent(encoded):fallback
  anchor.click()
  window.setTimeout(()=>URL.revokeObjectURL(url),1000)
}


export type Release = {title:string;summary:string;description:string;tags:string[];recommendation:string;cover_brief:string}

export type Audit = {summary:string;issues:{severity:string;issue:string;evidence:string;fix:string}[];
  facts:{key:string;value:string;evidence:string;replaces:string|null}[]}

export async function fileContent(file:File) {
  const bytes=new Uint8Array(await file.arrayBuffer())
  let raw=''
  for(let offset=0;offset<bytes.length;offset+=16384) {
    raw+=String.fromCharCode(...bytes.subarray(offset,offset+16384))
  }
  return btoa(raw)
}

export async function imageContent(path:string) {
  return (await request(path)).blob()
}
