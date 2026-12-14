import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  const api=async(method,path,data)=>{
    const response=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(response.ok(),await response.text())
    return response.json()
  }
  const get=path=>api('GET',path)
  async function waitAudit(){
    const id=new URL(page.url()).pathname.split('/').at(-1)
    for(let attempt=0;attempt<150;attempt++){
      const job=await get('/creative/'+id)
      if(job.state==='done'){
        await page.getByRole('heading',{name:'审稿结果'}).waitFor()
        return
      }
      assert.notEqual(job.state,'failed',job.error)
      await page.waitForTimeout(1000)
    }
    throw Error('Audit did not finish within the test window.')
  }
  const send=(path,data)=>api('POST',path,data)
  const put=(path,data)=>api('PUT',path,data)
  await put('/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:3300})
  const {id:project}=await send('/projects',{title:'雪中夜站',brief:'林青从未离开车站，始终以第三人称有限视角书写。'})
  const {id:chapter}=await send(`/projects/${project}/chapters`,{title:'一张车票'})
  const path='/chapters/'+chapter
  const before=await get(path)
  const unaltered='远处的风把雪吹到站台的第一道台阶。'
  const {id:base}=await put(path,{base:before.head_id,body:'我叫林青。我推开车站的门走到站台，靠着栏杆继续等末班车。\n'+unaltered})
  await put(path+'/contract',{base:0,pov:'第三人称限知，始终以林青为视角，正文禁止第一人称叙述',setting:'午夜车站',
    goal:'林青从候车室走到站台等待末班车',required:['车站'],forbidden:[],information:'末班车还没到',
    emotion:'平静地等待',foreshadowing:'',ending:'雪落在第一道台阶'})
  const reviewUrl=url+'/works/'+project+'/'+chapter+'/review'
  await page.goto(reviewUrl)
  await page.getByRole('button',{name:'预览审稿计划'}).click()
  await page.getByRole('button',{name:'确认并执行'}).click()
  await waitAudit()
  const auditId=page.url().split('/').at(-1)
  const audit=await get('/creative/'+auditId)
  const issues=audit.output.data.issues
  const issue=issues.findIndex(row=>row.severity!=='建议'&&row.evidence.includes('我')&&!row.evidence.includes('\n'))
  assert(issue>=0,'Actual review returned no eligible first-person issue.')
  await page.goto(reviewUrl)
  const {id:task}=await send(path+'/audit-repair',{audit_id:auditId,issue_index:issue,request_key:crypto.randomUUID()})
  await page.goto(url+'/tasks/'+task)
  await page.getByRole('button',{name:'确认并排队'}).click()
  await page.getByRole('button',{name:'采纳并保存新版本'}).waitFor({timeout:150000})
  assert.equal((await get(path)).head_id,base)
  await page.getByRole('button',{name:'采纳并保存新版本'}).click()
  await page.getByRole('link',{name:'查看自动复审任务'}).click()
  await waitAudit()
  const next=await get(path)
  assert.notEqual(next.head_id,base)
  assert.equal(next.current.body.split('\n').at(-1),unaltered)
  assert.equal((await get(path+'/publication')).official,null)
  console.log('Actual audit repair: version preserved until approval, neighboring paragraph retained, automatic re-audit completed.')
}finally{await browser.close()}
