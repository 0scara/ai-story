import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  async function api(method,path,data){
    const result=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(result.ok(),await result.text())
    return result.json()
  }
  const {id:project}=await api('POST','/projects',{title:'原创车站合同验收'})
  await api('PUT','/models/bindings',{project_id:project,role:'主笔',config:{
    model:'qwen3.5:4b-mlx',context:12288,max_output:2500
  }})
  const {id:chapter}=await api('POST',`/projects/${project}/chapters`,{title:'空站'})
  const {id:later}=await api('POST',`/projects/${project}/chapters`,{title:'车票'})
  const {head_id}=await api('GET','/chapters/'+chapter)
  const {id:base}=await api('PUT','/chapters/'+chapter,{base:head_id,
    body:'林青推开旧站的门。天还没亮，候车室的灯却亮着。她发现凳子底下卡着一张写有午夜的旧车票。她拿起车票，隔着玻璃发现站钟已经停了。'})
  async function suggest(id,label){
    await page.goto(`${url}/works/${project}/${id}/review`)
    await page.getByRole('button',{name:'查找可用的本机模型'}).click()
    await page.getByLabel('临时模型').selectOption('qwen3.5:9b-mlx')
    await page.getByRole('button',{name:label}).click()
    await page.getByRole('button',{name:'确认并执行'}).click()
    const key=page.url().split('/').at(-1)
    let job
    for(let i=0;i<110;i++){
      job=await api('GET','/creative/'+key)
      if(job.state==='review')break
      assert.notEqual(job.state,'failed',job.error)
      await page.waitForTimeout(1000)
    }
    assert.equal(job.state,'review')
    assert(job.output.model_result.elapsed_ms>0 && job.snapshot.model.model==='qwen3.5:9b-mlx')
    assert.equal((await api('GET','/chapters/'+id+'/publication')).contract,null)
    await page.getByRole('button',{name:'确认并保存章节合同'}).click()
    await page.getByText('创作合同 V1',{exact:true}).waitFor()
    assert.equal((await api('GET','/chapters/'+id+'/publication')).official,null)
    return job
  }
  await suggest(chapter,'AI 从正文提取合同')
  assert.equal((await api('GET','/chapters/'+chapter)).head_id,base)
  const next=await suggest(later,'AI 拟定本章计划')
  assert.equal(next.snapshot.data.chapter_contract.signature.previous.status,'未定稿工作稿')
  assert.equal((await api('GET','/chapters/'+later)).current.body,'')
  await page.getByLabel(/从前文工作稿试写/).check()
  await page.getByLabel('目标字符数').fill('180')
  await page.getByRole('button',{name:'预览初稿计划'}).click()
  page.on('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'确认并执行'}).click()
  await page.getByRole('button',{name:'采纳为工作稿'}).click({timeout:120000})
  await page.waitForURL('**/works/'+project+'/'+later)
  assert((await api('GET','/chapters/'+later)).current.body.length>0)
  assert.equal((await api('GET','/chapters/'+later+'/publication')).official,null)
  console.log('Real working-context draft accepted while previous chapter remained unfinalized.')
  console.log('Real qwen3.5:9b-mlx and Chrome (invalid configured 4b preserved): source extraction and continuation planning, approval saves only contract.')
}finally{await browser.close()}
