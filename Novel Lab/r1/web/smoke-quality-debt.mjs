import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  async function api(method,path,data){
    const response=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(response.ok(),await response.text())
    return response.json()
  }
  await api('PUT','/models/profile',{model:'qwen3.5:9b-mlx',context:12288,max_output:3300})
  const {id:project}=await api('POST','/projects',{title:'站台编辑验收'})
  const {id:first}=await api('POST',`/projects/${project}/chapters`,{title:'等车'})
  const {id:second}=await api('POST',`/projects/${project}/chapters`,{title:'车灯'})
  const path='/chapters/'+first
  const blank=await api('GET',path)
  await api('PUT',path,{base:blank.head_id,body:'林青到了车站，在候车室坐了下来。她坐着，坐着没动。她保持着坐着的姿态，在椅子上坐了很久。她低头看了看手里握着的车票，车票上写着发车时间是二十三点整。'})
  await api('PUT',path+'/contract',{base:0,pov:'第三人称',setting:'夜里的车站',goal:'林青到车站等待列车',
    required:['车站'],forbidden:[],information:'末班车二十三点发车',emotion:'等候',foreshadowing:'',ending:'林青在候车室坐着'})
  const {id:audit}=await api('POST','/creative'+path+'/audit',{request_key:crypto.randomUUID()})
  await api('POST','/creative/'+audit+'/actions',{action:'confirm'})
  let result
  for(let i=0;i<120;i++){
    result=await api('GET','/creative/'+audit)
    if(result.state==='done')break
    assert.notEqual(result.state,'failed',result.error)
    await page.waitForTimeout(1000)
  }
  assert.equal(result.state,'done')
  const index=result.output.data.issues.findIndex(item=>item.severity!=='阻断')
  assert(index>=0,'Actual review did not suggest any deferrable problem.')
  const root=url+'/works/'+project
  await page.goto(root+'/'+first+'/review')
  await page.getByText('将非阻断问题登记为质量债务',{exact:true}).click()
  await page.getByLabel(/审稿问题/).selectOption(String(index))
  await page.getByLabel(/最晚复核章节/).selectOption(second)
  await page.getByLabel('延期理由').fill('验收记录：等全书复核节奏时处理')
  await page.getByRole('button',{name:'登记质量债务'}).click()
  await page.getByText(result.output.data.issues[index].issue+' · 待处理',{exact:true}).waitFor()
  await page.goto(root+'/facts')
  await page.getByText('全书复核',{exact:true}).click()
  await page.getByText('0 / 2 章已定稿 · 1 项开放质量债务',{exact:true}).waitFor()
  await page.getByText('处理与历史记录',{exact:true}).click()
  await page.getByLabel(/处理状态/).selectOption('已接受')
  await page.getByLabel('处理记录').fill('人工复核验收，接受局部节奏变化')
  await page.getByRole('button',{name:'保存处理记录'}).click()
  await page.getByText('0 项未关闭 · 未关闭条目随成品包导出。',{exact:true}).waitFor()
  await page.getByText('0 / 2 章已定稿 · 0 项开放质量债务',{exact:true}).waitFor()
  await page.getByLabel(/显示已关闭条目/).check()
  await page.getByText(/已接受 · 最晚复核/).waitFor()
  console.log('Actual audit to debt: registered, surfaced in whole-book review, accepted and retained in history.')
}finally{await browser.close()}
