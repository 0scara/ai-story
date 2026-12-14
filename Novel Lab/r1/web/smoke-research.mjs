import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  const request=async(method,path,data)=>{
    const result=await page.request.fetch(url+'/api/v1'+path,{method, data,headers:{'X-Novel-Token':token}})
    assert(result.ok(),await result.text())
    return result.json()
  }
  await request('PUT','/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:1400})
  await page.goto(url+'/discover')
  await page.getByRole('button',{name:'添加 Apple Books 榜单'}).click()
  const sync=page.waitForResponse(res=>res.url().endsWith('/sync'),{timeout:45000})
  await page.getByRole('button',{name:'在线采集快照'}).click()
  const syncReply=await sync
  assert(syncReply.ok(),await syncReply.text())
  await page.getByRole('button',{name:'预览市场报告计划'}).click()
  await page.getByRole('button',{name:'确认并执行'}).click()
  await page.getByRole('button',{name:'确认报告'}).waitFor({timeout:180000})
  const marketId=page.url().split('/').at(-1)
  const report=await request('GET','/research/'+marketId)
  const market=report.market
  assert.equal(market.count,10)
  assert.equal(market.prior,null)
  assert(report.steps[0].output.data.hypotheses.every(h=>h.evidence.every(rank=>market.evidence.some(item=>item.rank===rank))))
  await page.getByRole('button',{name:'确认报告'}).click()
  await page.getByText('已确认',{exact:true}).waitFor()
  console.log('Apple Books actual rows:',market.count,'hypotheses:',report.steps[0].output.data.hypotheses.length,
    'model time:',report.steps[0].output.model_result.elapsed_ms,'ms')

  const opening='黄昏一到，旧站的检票钟就会倒着走。许南原以为是机芯受潮，直到一个湿透的信封从钟摆后面滑下来。信封没有称呼，背面只写着次日零点。站长提醒她，末班车停运已经十年。她试着把信封塞回原处，钟声忽然跳过了最后一格。';
  const ending='午夜之前，许南找到了昨天的检票记录，才发觉旧站只是按照停驶当晚的班表重复报时。她把出站口的灯灭了一次，又重新点亮。钟摆在那一记迟来的钟声里停稳，门外的人摘下帽子，把一张没有剪过的车票放在台阶上。';
  await page.goto(url+'/knowledge/corpus')
  await page.getByLabel('批次名称').fill('原创新作拆解验收')
  await page.getByLabel('从文件读取').setInputFiles({name:'旧站钟声.md',mimeType:'text/markdown',
    buffer:Buffer.from('# 旧站钟声\n\n## 信封\n'+opening+'\n\n## 车票\n'+ending)})
  await page.getByLabel('素材名称').waitFor()
  await page.getByText('已读入 2 章',{exact:true}).waitFor()
  await page.getByLabel('来源或链接').fill('测试脚本生成的原创验收样稿')
  await page.getByLabel('许可说明').fill('本次测试原创文字，可在本机用于分析')
  await page.getByRole('button',{name:'预览拆书计划'}).click()
  await page.getByRole('button',{name:'确认并执行'}).click()
  await page.getByRole('button',{name:'确认报告'}).waitFor({timeout:210000})
  const key=page.url().split('/').at(-1)
  const study=await request('GET','/research/'+key)
  assert.equal(study.coverage.done,2)
  assert(study.steps.every((step,i)=>step.output.data.findings.every(f=>[opening,ending][i].includes(f.quote))))
  await page.getByRole('button',{name:'保存为候选技法'}).first().click()
  await page.getByRole('link',{name:'查看已保存的停用候选'}).waitFor()
  const result=await request('GET','/research/'+key)
  const id=result.steps.flatMap(step=>step.saved_methods)[0].asset_id
  const asset=await request('GET','/knowledge/assets/'+id)
  assert.equal(asset.current.enabled,0)
  assert(!asset.current.template.includes(opening)&&!asset.current.template.includes(ending))
  console.log('Corpus actual sections:',study.coverage.done,'provenance checked, disabled method draft:',!!id)
}finally{await browser.close()}
