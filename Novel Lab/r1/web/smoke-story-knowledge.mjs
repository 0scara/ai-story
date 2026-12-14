import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('Use an isolated test service.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  const token=(await (await page.request.get(url+'/api/v1/session')).json()).token
  async function api(method,path,data){
    const res=await page.request.fetch(url+'/api/v1'+path,{method,data,headers:{'X-Novel-Token':token}})
    assert(res.ok(),await res.text())
    return res.json()
  }
  const {id:project}=await api('POST','/projects',{title:'站钟写作验收'})
  await api('POST',`/projects/${project}/chapters`,{title:'进入旧站'})
  const {id:second}=await api('POST',`/projects/${project}/chapters`,{title:'打开钟壳'})
  await page.goto(url+'/works/'+project+'/facts')
  await page.getByRole('button',{name:'编辑知情时间线'}).click()
  await page.getByRole('button',{name:'添加秘密'}).click()
  await page.getByLabel('秘密名称').fill('钟里的电台')
  await page.getByLabel('仅作者可见的真相').fill('只有林青知道发报人是谁。')
  await page.getByLabel('计划首次告诉读者的章节').selectOption(second)
  await page.getByLabel('读者可知道的信息').fill('钟里是一台收报机。')
  await page.getByLabel(/提前揭露检查语句/).fill('钟里是一台收报机')
  await page.getByRole('button',{name:'添加人物知情记录'}).click()
  await page.getByLabel('人物',{exact:true}).fill('林青')
  await page.getByLabel('从哪一章生效').selectOption(second)
  await page.getByLabel('人物知情状态',{exact:true}).selectOption('知道')
  await page.getByLabel('人物的实际判断').fill('找到失踪的电台')
  await page.getByRole('button',{name:'保存知情版本'}).click()
  await page.getByText('当前 V1 · 1 条秘密').waitFor()
  await page.getByText('历史版本',{exact:true}).click()
  await page.getByRole('button',{name:'载入版本以编辑'}).click()
  await page.getByLabel('仅作者可见的真相').fill('只有林青知道电台何时发报。')
  await page.getByRole('button',{name:'保存知情版本'}).click()
  await page.getByText('当前 V2 · 1 条秘密').waitFor()
  const past=await api('GET',`/projects/${project}/story-knowledge?revision=1`)
  assert.equal(past.secrets[0].truth,'只有林青知道发报人是谁。')
  assert.equal(past.secrets[0].beliefs[0].chapter_id,second)
  console.log('Story timeline UI: project-scoped chapter selection and preserved version 1 after saving version 2.')
}finally{await browser.close()}
