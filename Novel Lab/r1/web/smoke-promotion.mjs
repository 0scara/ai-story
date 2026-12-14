import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  async function api(method,path,data){
    const response=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(response.ok(),await response.text())
    return response.json()
  }
  const create=(path,data)=>api('POST',path,data)
  const put=(path,data)=>api('PUT',path,data)
  const get=path=>api('GET',path)
  await put('/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:1600})
  const {id:project}=await create('/projects',{title:'夜灯未灭',brief:'原创悬疑短篇，老站深夜重新点灯。'})
  const {id:chapter}=await create(`/projects/${project}/chapters`,{title:'最后一封信'})
  const before=await get('/chapters/'+chapter)
  const body='列车停运十年的夜里，林青重新点起车站的最后一盏灯。她捡到一个没有写地址的旧信封。回班的车头灯照到地下，一行小字才显出来。'
  const {id:version}=await put('/chapters/'+chapter,{base:before.head_id,body})
  await put(`/chapters/${chapter}/contract`,{base:0,pov:'第三人称',setting:'旧车站',goal:'找到旧信',
    required:['车站'],forbidden:[],information:'谁寄给过去',emotion:'悬念',foreshadowing:'列车灯',ending:'看到小字'})
  await create(`/chapters/${chapter}/publication`,{base:version,contract_revision:1,facts:[],
    request_key:crypto.randomUUID(),review:'原创验收样稿，经脚本核对转为正式稿'})
  await page.goto(url+'/works/'+project+'/facts')
  await page.getByRole('button',{name:'预览成品资料生成计划'}).click()
  await page.getByRole('button',{name:'确认并执行'}).click()
  await page.getByRole('button',{name:'确认并保存成品资料'}).click({timeout:180000})
  await page.getByText('新建运营方案',{exact:true}).click()
  await page.getByLabel('平台或渠道').fill('作品试读交流会')
  await page.getByLabel('发布目标').fill('邀请读者参加一周的试读。')
  await page.getByRole('button',{name:'预览运营方案计划'}).click()
  await page.getByText('平台规则待核验。方案按通用发布安排起草。').waitFor()
  await page.getByRole('button',{name:'确认并执行'}).click()
  await page.getByRole('button',{name:'确认并保存运营方案'}).click({timeout:180000})
  await page.getByRole('link',{name:'返回发布运营'}).waitFor()
  const history=await get('/creative/projects/'+project+'/promotion')
  const approved=await get('/creative/'+history[0].job_id)
  assert.equal(approved.state,'done')
  assert.equal(approved.snapshot.data.promotion.rule,null)
  assert(approved.output.data.schedule.length>=2)
  assert(approved.output.data.promotional_copy.length>10&&approved.output.data.video.length>10)
  console.log('Actual promotion approved:',approved.output.data.schedule.length,'schedule steps; copy and video script; rules unverified.')
} finally { await browser.close() }
