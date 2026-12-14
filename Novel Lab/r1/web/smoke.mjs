import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

import { chromium } from 'playwright-core'

const base = process.env.NOVEL_R1_TEST_URL
if (!base || !process.env.NOVEL_R1_DB || !process.env.NOVEL_R1_LEGACY_DB) {
  throw new Error('Set an isolated test DB, a legacy snapshot, and the test URL.')
}
const browser = await chromium.launch({ channel:'chrome', headless:true })
let worker
try {
  const context = await browser.newContext({ viewport: {width:1440,height:900} })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const waitOptions = { timeout: 120_000 }
  await page.goto(base)
  await page.getByRole('heading', {name:'作品', exact:true}).waitFor()
  for (const name of ['作品','发现','创作任务','知识库']) {
    await page.getByRole('navigation',{name:'工作空间'}).getByRole('link',{name,exact:true}).waitFor()
  }
  await page.getByRole('link',{name:'知识库',exact:true}).click()
  if (process.env.NOVEL_STAGE_LEGACY_FIXTURE==='1'){
    await page.getByText('隔离验收旧稿',{exact:true}).waitFor()
  } else {
    await page.getByText('未找到旧版数据库',{exact:true}).waitFor()
  }
  await page.getByRole('link',{name:'设置',exact:true}).click()
  await page.getByRole('button',{name:'发现模型'}).click()
  const inventory = await page.getByRole('status').filter({hasText:'个本机模型'}).textContent()
  await page.getByLabel('已发现模型').selectOption('qwen3.5:9b-mlx')
  const probeResponse = page.waitForResponse(r => r.url().endsWith('/api/v1/models/probe'), waitOptions)
  await page.getByRole('button',{name:'实测生成'}).click()
  const probe = await (await probeResponse).json()
  assert.equal(probe.text_generation, true, JSON.stringify(probe))
  assert.equal(probe.structured_output, true, JSON.stringify(probe))
  await page.getByText(/文本生成通过 · 结构化输出通过/).waitFor()
  await page.getByRole('button',{name:'保存模型'}).click()
  await page.getByText(/写作模型已保存/).waitFor()
  console.log('Model discovery:', inventory)
  console.log('Real model probe:', JSON.stringify(probe))

  await page.getByRole('navigation',{name:'工作空间'}).getByRole('link',{name:'作品',exact:true}).click()
  await page.getByRole('button',{name:'新建作品'}).click()
  await page.getByLabel('书名',{exact:true}).fill('潮汐邮局')
  await page.getByLabel('作品设定',{exact:true}).fill('原创测试。修表匠林青在深夜的车站收到一封未寄出的信。')
  await page.getByRole('button',{name:'创建并打开'}).click()
  await page.getByRole('button',{name:'添加章节',exact:true}).click()
  await page.getByRole('textbox',{name:'章名',exact:true}).fill('雨夜来信')
  await page.getByRole('button',{name:'添加章节',exact:true}).last().click()
  const editor = page.getByRole('textbox',{name:'章节正文'})
  await editor.fill('林青站在站牌下，把那封没有邮戳的信收进衣袋。')
  await editor.press('End')
  await editor.press('Enter')
  await page.keyboard.insertText('站钟跳了一格，雨仍然没有停。')
  await page.getByText('已保存 V2',{exact:true}).waitFor()
  const chapterURL = page.url()

  const failingSave = async (route) => {
    if (route.request().method() === 'PUT') await route.abort()
    else await route.continue()
  }
  await page.route('**/api/v1/chapters/*', failingSave)
  await editor.press('End')
  await page.keyboard.insertText(' 他没有看见来人。')
  await page.getByRole('alert').waitFor()
  const second = await context.newPage()
  await second.goto(chapterURL)
  assert(!(await second.getByRole('textbox',{name:'章节正文'}).innerText()).includes('他没有看见来人'))
  await second.close()
  await page.unroute('**/api/v1/chapters/*', failingSave)
  await page.reload()
  assert((await editor.innerText()).includes('他没有看见来人'))
  await page.getByText('已保存 V3',{exact:true}).waitFor()

  await page.getByLabel('目标段落').selectOption('1')
  await page.getByLabel('改写要求').fill('改写为一句更有画面感的中文小说正文，保留雨、站钟以及林青没看见来人的事实。')
  const editorShot = process.env.NOVEL_R1_SHOT_PREFIX
  if (editorShot) await page.screenshot({path:editorShot+'-editor.png'})
  await page.getByRole('button',{name:'预览执行计划'}).click()
  await page.getByRole('button',{name:'确认并排队'}).click()
  await page.getByRole('button',{name:'暂停',exact:true}).click()
  await page.getByRole('button',{name:'恢复',exact:true}).waitFor()
  await page.reload()
  await page.getByRole('button',{name:'恢复',exact:true}).click()

  worker = spawn(fileURLToPath(new URL('../.venv/bin/python', import.meta.url)), ['-m','novel_r1','worker'], {cwd:new URL('../',import.meta.url), stdio:'inherit'})
  await page.getByRole('button',{name:'采纳并保存新版本'}).waitFor(waitOptions)
  await page.getByText('提案已保存，等待人工审批',{exact:true}).waitFor()
  await page.getByRole('button',{name:'行内差异'}).click()
  await page.locator('ins,del').first().waitFor()
  await page.getByRole('button',{name:'并排对比'}).click()
  if (editorShot) {
    await page.screenshot({path:editorShot+'-proposal.png'})
    await page.setViewportSize({width:1024,height:800})
    await page.screenshot({path:editorShot+'-1024.png'})
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  }
  const approval = page.waitForResponse(r => r.url().endsWith('/decision'))
  await page.getByRole('button',{name:'采纳并保存新版本'}).click()
  const committed = (await (await approval).json()).version
  assert(committed)
  await page.getByText('已采纳',{exact:true}).waitFor()
  await page.getByRole('link',{name:'打开章节'}).click()
  await page.getByText('已保存 V4',{exact:true}).waitFor()
  assert((await editor.innerText()).includes('林青站在站牌下，把那封没有邮戳的信收进衣袋。'))
  assert.deepEqual(errors,[])
  console.log('Chrome end-to-end passed: draft save and reload isolation, plan confirm, pause, resume, real inference, SSE, diff, approval and chapter V4.')
} finally {
  if (worker) worker.kill('SIGTERM')
  await browser.close()
}
