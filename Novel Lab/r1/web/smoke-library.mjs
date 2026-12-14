import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const url=process.env.NOVEL_TEST_URL
if(!url)throw new Error('The test needs an isolated local installation.')
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage()
  page.on('dialog',dialog=>dialog.accept())
  await page.goto(url+'/works/import')
  await page.getByLabel('本地文件',{exact:true}).setInputFiles({name:'原创样本.md',mimeType:'text/markdown',
    buffer:Buffer.from('序章\n车站的月光。\n\n## 第一章 来信\n灯火照过站牌。')})
  await page.getByRole('button',{name:'预览章节拆分'}).click()
  await page.getByRole('heading',{name:'2 章',exact:true}).waitFor()
  await page.getByRole('button',{name:'确认导入为新作品'}).click()
  await page.getByRole('button',{name:'归档作品'}).click()
  await page.getByRole('button',{name:'恢复到书架'}).click()
  await page.getByRole('button',{name:'复制工作稿'}).click()
  await page.getByRole('button',{name:'确认复制'}).click()
  await page.getByRole('heading',{name:'原创样本 副本',exact:true}).waitFor()
  await page.getByRole('button',{name:'搜索（⌘K）'}).click()
  await page.getByLabel('关键词').fill('灯火照过')
  await page.getByRole('dialog').getByRole('link',{name:/第一章 来信/}).waitFor()
  await page.keyboard.press('Escape')
  await page.getByRole('link',{name:'事实与成品'}).click()
  await page.getByLabel('本地封面文件').setInputFiles(process.env.NOVEL_TEST_ROOT+'/cover.png')
  await page.getByRole('button',{name:'上传并预览封面'}).click()
  await page.getByRole('img',{name:'封面预览 V1'}).waitFor()
  await page.getByRole('button',{name:'设为正式封面'}).click()
  await page.getByRole('button',{name:/V1 · 正式封面/}).waitFor()
  await page.goto(url+'/discover')
  await page.getByRole('button',{name:'添加 Apple Books 榜单'}).click()
  const sync=page.waitForResponse(response=>response.url().endsWith('/sync'),{timeout:45000})
  await page.getByRole('button',{name:'在线采集快照'}).click()
  const syncResult=await sync
  assert(syncResult.ok(),await syncResult.text())
  await page.getByRole('link',{name:'查看原始证据',exact:true}).first().waitFor({timeout:30000})
  const links=page.getByRole('link',{name:'查看原始证据',exact:true})
  const count=await links.count()
  assert(count>0&&count<=10)
  assert((await links.first().getAttribute('href')).startsWith('https://books.apple.com/'))
  await page.getByText('只有一期快照，涨跌未知。',{exact:true}).waitFor()
  console.log('Browser verified manuscript import, archive/restore, independent copy, Chinese project search, approved PNG cover, live Apple Books chart:',count,'entries.')
}finally{await browser.close()}
