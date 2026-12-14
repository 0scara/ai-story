import type { FormEvent } from 'react'

export type Contract={
  pov:string;setting:string;goal:string;required:string[];forbidden:string[]
  information:string;emotion:string;foreshadowing:string;ending:string
}

export const requirements=[
  ['pov','叙事视角',100,true],['setting','时间地点',300,true],['goal','人物目标与必须事件',500,true],
  ['information','信息释放',800,false],['emotion','情绪目标',300,true],
  ['foreshadowing','伏笔',800,false],['ending','章节结尾',500,true],
] as const

export function ContractForm({value,busy,label,onSave}:{value?:Contract;busy:boolean;label:string;onSave:(value:Contract)=>void}){
  function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const fields=new FormData(event.currentTarget)
    const text=(key:string)=>String(fields.get(key)??'').trim()
    const terms=(key:string)=>text(key).split('\n').map(line=>line.trim()).filter(Boolean)
    const content=Object.fromEntries(requirements.map(([key])=>[key,text(key)]))
    onSave({...content,required:terms('required'),forbidden:terms('forbidden')} as Contract)
  }
  return <form className="form compose" onSubmit={submit}>
    {requirements.map(([key,title,max,required])=><label key={key}>{title}
      <textarea name={key} rows={2} required={required} maxLength={max} defaultValue={value?.[key]}/></label>)}
    <div className="field-grid">
      <label>正文必含文字（每行一项）<textarea name="required" rows={3} defaultValue={value?.required.join('\n')}/></label>
      <label>正文禁用文字（每行一项）<textarea name="forbidden" rows={3} defaultValue={value?.forbidden.join('\n')}/></label>
    </div>
    <button className="primary" disabled={busy}>{label}</button>
  </form>
}
