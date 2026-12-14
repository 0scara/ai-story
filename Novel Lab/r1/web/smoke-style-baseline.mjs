import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  async function api(method,path,data){
    const reply=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(reply.ok(),await reply.text())
    return reply.json()
  }
  await api('PUT','/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:2000})
  const {id:project}=await api('POST','/projects',{title:'深夜车站验收'})
  const {id:chapter}=await api('POST',`/projects/${project}/chapters`,{title:'等车'})
  const path='/chapters/'+chapter
  const blank=await api('GET',path)
  const {id:base}=await api('PUT',path,{base:blank.head_id,body:'林青望着车站的玻璃窗，想起出门前没有关灯。她继续站在门口，看着一辆车经过。'})
  const sample='雨沿着窗台流下来，远处的铁轨还亮着。站台上只有两个人。林青隔着玻璃看了一眼路牌。“怎么不点灯？”她想起昨晚那阵断断续续的钟声，却没开口，只是把手插回口袋。'.repeat(4)
  await page.goto(url+'/works/'+project)
  await page.getByRole('button',{name:'新建文风基准'}).click()
  await page.getByLabel('基准名称').fill('克制的夜景')
  await page.getByLabel('叙述视角').fill('第三人称限知')
  await page.getByLabel('写作与精修指导').fill('保留林青的心理活动，用一个具体动作表现犹豫，不增加新人物或时间。')
  await page.getByLabel('样稿来源').fill('原创隔离验收稿')
  await page.getByLabel('权利说明').fill('本次验收自撰')
  await page.getByLabel('样稿正文').fill(sample)
  await page.getByRole('button',{name:'预览文风统计'}).click()
  await page.getByText('句长中位数',{exact:true}).waitFor()
  await page.getByRole('button',{name:'保存基准版本'}).click()
  await page.getByRole('button',{name:'锁定此版本'}).click()
  await page.getByText('当前作品锁定 V1',{exact:true}).waitFor()
  const {id:task}=await api('POST','/tasks',{chapter_id:chapter,base_id:base,paragraph:0,
    instruction:'缩短重复的动作表述，保留忘记关灯的心理活动。',request_key:crypto.randomUUID()})
  const planned=await api('GET','/tasks/'+task)
  assert.equal(planned.snapshot.style_baseline.revision,1)
  assert(!JSON.stringify(planned.snapshot.messages).includes(sample))
  await page.goto(url+'/tasks/'+task)
  await page.getByRole('button',{name:'确认并排队'}).click()
  let output
  for(let i=0;i<120;i++){
    output=await api('GET','/tasks/'+task)
    if(output.state==='review')break
    assert.notEqual(output.state,'failed',output.error)
    await page.waitForTimeout(1000)
  }
  assert.equal(output.state,'review')
  assert(output.style_comparison.original.characters>0&&output.style_comparison.replacement.characters>0)
  await page.getByText('文风统计对比',{exact:true}).click()
  await page.getByRole('button',{name:'拒绝',exact:true}).click()
  await page.getByText('已拒绝',{exact:true}).waitFor()
  assert.equal((await api('GET',path)).head_id,base)
  console.log('Actual browser and local model: preview, version pin, localized proposal comparison, reject preserves original.')
}finally{await browser.close()}
