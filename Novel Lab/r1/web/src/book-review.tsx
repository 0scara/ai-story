import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useLoad } from './api'

type Check={chapters:number;blockers:{chapter:string;title:string;issue:string}[];
  repeats:{first_id:string;first_title:string;second_id:string;second_title:string;evidence:string}[];
  unverified_disclosures:{chapter:string;title:string}[];open_debt:number}

export function BookReview({project,revision}:{project:string;revision:number}){
  const {data,error,refresh}=useLoad<Check>(`/projects/${project}/book-review`)
  useEffect(()=>{if(revision)refresh()},[revision,refresh])
  const chapter=(id:string,title:string)=><Link className="text-link" to={`/works/${project}/${id}/review`}>{title}</Link>
  return <details className="panel task-section"><summary>全书复核</summary>
    {error&&<p role="alert">{error}</p>}
    {data&&<>
      <p>{data.chapters?(`${data.chapters-data.blockers.length} / ${data.chapters} 章已定稿`):'尚无章节'} · {data.open_debt} 项开放质量债务</p>
      {!!data.blockers.length&&<ul>{data.blockers.map(item=><li key={item.chapter}>{chapter(item.chapter,item.title)} · {item.issue}</li>)}</ul>}
      <h3>跨章重复段落</h3>
      {data.repeats.length?<ul>{data.repeats.map((item,index)=><li key={index}>
        {chapter(item.first_id,item.first_title)}、{chapter(item.second_id,item.second_title)}
        <p>原文「{item.evidence}」</p></li>)}</ul>:<p>已定稿章节未检出完全重复的长段落。</p>}
      {!!data.unverified_disclosures.length&&<><h3>缺少正式原文证据的揭露计划</h3>
        <ul>{data.unverified_disclosures.map((item,index)=><li key={index}>{chapter(item.chapter,item.title)}</li>)}</ul></>}
    </>}
  </details>
}
