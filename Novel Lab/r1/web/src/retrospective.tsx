import { Link } from 'react-router-dom'
import { useLoad } from './api'

type Count={reported:number;sum:number|null}
type Report={observations:{
  audit_runs:number;findings:Record<string,number>;rewrite_decisions:Record<string,number>;outputs:number;
  style_breakdown:{revision:number;accepted:number;rejected:number}[];
  usage:{elapsed_ms:Count;input_tokens:Count;output_tokens:Count}};
  sources:{audits:{job_id:string;title:string;version_id:string;same_head:boolean}[];rewrites:{id:string;state:string}[];
    outputs:{kind:string;id:string}[]};
  hypotheses:{inference:string;next:string}[]}

export function Retrospective({project}:{project:string}){
  const {data,error}=useLoad<Report>(`/projects/${project}/retrospective`)
  const obs=data?.observations
  const decisions=obs?.rewrite_decisions
  const states:Record<string,string>={accepted:'已采纳',rejected:'已拒绝',pending:'待审批',cancelled:'已取消',paused:'已暂停'}
  return <details className="panel task-section"><summary>创作复盘</summary>
    {error&&<p role="alert">{error}</p>}
    {obs&&data&&<>
      <h3>实际记录</h3>
      <p>{obs.audit_runs} 次历史审稿 · {obs.findings['阻断']??0} 次阻断问题记录 · {obs.findings['一般']??0} 次一般问题记录</p>
      <p>段落提案 · 采纳 {decisions?.accepted??0} · 拒绝 {decisions?.rejected??0} · 待审批 {decisions?.pending??0} · 已取消 {decisions?.cancelled??0} · 已暂停 {decisions?.paused??0}</p>
      {obs.style_breakdown.map(row=><p key={row.revision}>使用文风基准 V{row.revision} · 采纳 {row.accepted} · 拒绝 {row.rejected}</p>)}
      <h3>已记录的模型用量</h3>
      <dl className="facts">{([
        ['输入 Token',obs.usage.input_tokens],['输出 Token',obs.usage.output_tokens],['耗时（毫秒）',obs.usage.elapsed_ms]
      ] as const).map(([label,item])=><div key={label}><dt>{label}</dt><dd>{item.sum??'未知'} · {item.reported} / {obs.outputs} 条产物有记录</dd></div>)}</dl>
      <p className="muted">仅汇总已保存产物及长章分段中，提供方报告的用量，失败调用和费用尚无完整记录。</p>
      {(!!data.sources.audits.length||!!data.sources.rewrites.length||!!data.sources.outputs.length)&&<details><summary>查看任务来源</summary>
        {data.sources.audits.map(row=><p key={row.job_id}><Link className="text-link" to={'/tasks/creative/'+row.job_id}>
          {row.title} · 审稿正文 {row.version_id.slice(0,8)}{row.same_head?'（当前工作稿）':''}</Link></p>)}
        {data.sources.rewrites.map(row=><p key={row.id}><Link className="text-link" to={'/tasks/'+row.id}>
          段落提案 · {states[row.state]??row.state}</Link></p>)}
        {data.sources.outputs.filter(row=>row.kind!=='rewrite'&&row.kind!=='audit').map(row=><p key={row.id}>
          <Link className="text-link" to={'/tasks/creative/'+row.id}>{row.kind==='goal'?'目标解析':row.kind==='draft-segment'?'长章分段':'创作任务'} {row.id.slice(0,8)}</Link></p>)}
      </details>}
      {!!data.hypotheses.length&&<section className="task-section"><h3>待验证的推断</h3>
        {data.hypotheses.map(row=><article key={row.inference}><p>{row.inference}</p><p>验证建议　{row.next}</p></article>)}
      </section>}
    </>}
  </details>
}
