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
  await api('PUT','/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:2600})
  await page.goto(url+'/discover/ideas')
  await page.getByRole('button',{name:'解析创作目标',exact:true}).click()
  await page.getByLabel('用自己的话描述创作目标').fill('写一个原创悬疑故事《站台旧钟》，在本地试读会分享，1800 字，分成 2 章。不要超自然情节。')
  await page.getByRole('button',{name:'预览目标解析'}).click()
  await page.getByRole('button',{name:'确认并执行'}).click()
  const goalId=page.url().split('/').at(-1)
  let parsed
  for(let i=0;i<120;i++){
    parsed=await api('GET','/creative/'+goalId)
    if(parsed.state==='review')break
    assert.notEqual(parsed.state,'failed',parsed.error)
    await page.waitForTimeout(1000)
  }
  assert.equal(parsed.state,'review')
  assert(parsed.output.model_result.elapsed_ms>0)
  await page.getByRole('heading',{name:'结构化创作目标'}).waitFor()
  await page.getByLabel('目标字符数').fill('1800')
  await page.getByLabel('章节数').fill('2')
  await page.getByLabel(/确认仅创建本机创意候选计划/).check()
  await page.getByRole('button',{name:'确认目标并预览候选计划'}).click()
  await page.getByRole('heading',{name:/创意候选 ·/}).waitFor()
  const ideaId=page.url().split('/').at(-1)
  const plan=await api('GET','/creative/'+ideaId)
  assert.equal(plan.state,'plan')
  assert.equal(plan.snapshot.data.confirmed_goal.target,1800)
  assert.equal(plan.snapshot.data.confirmed_goal.chapters,2)
  assert.equal(plan.snapshot.data.confirmed_goal.local_only,true)
  assert.deepEqual(await api('GET','/projects'),[])
  const {id:project}=await api('POST','/projects',{title:'复盘空项目验收'})
  await page.goto(url+'/works/'+project+'/facts')
  await page.getByText('创作复盘',{exact:true}).click()
  await page.getByText('0 次历史审稿 · 0 次阻断问题记录 · 0 次一般问题记录').waitFor()
  console.log('Actual goal extraction and approved candidate plan in Chrome; retrospective empty view verified.')
}finally{await browser.close()}
