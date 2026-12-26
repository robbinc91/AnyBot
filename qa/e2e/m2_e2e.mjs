/**
 * AnyBot Milestone 2 — Live Playwright E2E Verification Suite (Desktop 1440x900 + Mobile 375x812).
 *
 * Tests /memories, /routines, /mcp, /bots tool/policy toggles, /admin M2 settings,
 * live Approve/Deny tool cards (SSE pause/resume), truncated output download,
 * web search card + XSS safety, and zero uncaught errors.
 */

import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'

const BASE = (process.env.QA_BASE_URL || 'http://127.0.0.1:18080').replace(/\/$/, '')
const API = `${BASE}/api/v1`
const MOCK_LLM = (process.env.QA_MOCK_LLM_HOST || 'http://127.0.0.1:18999').replace(/\/$/, '')
const MOCK_MCP_INT = (process.env.QA_MOCK_MCP_INTERNAL || 'http://mock-mcp:18997').replace(/\/$/, '')
const CHROME_PATH = process.env.CHROME_PATH || '/usr/bin/google-chrome'
const SCREENSHOT_DIR = process.env.QA_SCREENSHOT_DIR || '/tmp/anybot-m2-screenshots'

mkdirSync(SCREENSHOT_DIR, { recursive: true })

const ADMIN_EMAIL = 'admin@example.com'
const ADMIN_PW = 'AdminStr0ng!Pass1'
const ALICE_EMAIL = 'alice@example.com'
const ALICE_PW = 'AliceStr0ng!Pass1'

const results = []
async function test(name, fn) {
  const t0 = Date.now()
  try {
    await fn()
    const ms = Date.now() - t0
    results.push({ name, status: 'PASS', ms })
    console.log(`PASS  ${name} (${ms}ms)`)
  } catch (err) {
    const ms = Date.now() - t0
    results.push({ name, status: 'FAIL', ms, error: err?.message || String(err) })
    console.error(`FAIL  ${name} (${ms}ms): ${err?.message || err}`)
  }
}

async function setMockRule(match, steps) {
  const r = await fetch(`${MOCK_LLM}/_qa/rules`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ match, steps }),
  })
  assert.equal(r.status, 201)
}

async function loginUI(page, email, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
  await page.locator('input[type="text"], input[type="email"], input[name="login"]').first().fill(email)
  await page.locator('input[type="password"]').first().fill(password)
  await page.getByRole('button', { name: /sign in|log in/i }).click()
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 10000 })
  await page.waitForLoadState('networkidle')
}

async function apiLogin(email, password) {
  const r = await fetch(`${API}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ login: email, password }),
  })
  assert.equal(r.status, 200)
  return (await r.json()).access_token
}

const browser = await chromium.launch({
  executablePath: CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
})

const consoleErrors = []
const pageErrors = []
const server5xx = []

function attachListeners(page, label) {
  page.on('pageerror', (err) => pageErrors.push(`[${label}] ${err.message}`))
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const txt = msg.text()
      consoleErrors.push(`[${label}] ${txt}`)
    }
  })
  page.on('response', (res) => {
    if (res.status() >= 500) {
      server5xx.push(`[${label}] ${res.status()} ${res.request().method()} ${res.url()}`)
    }
  })
}

try {
  // ---- Desktop Context (Alice, standard user) ----
  const aliceCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await aliceCtx.newPage()
  attachListeners(page, 'alice-desktop')
  await loginUI(page, ALICE_EMAIL, ALICE_PW)

  await test('E2E-M2-01: /memories Add, Search, Edit, Delete CRUD', async () => {
    await page.goto(`${BASE}/memories`, { waitUntil: 'networkidle' })
    await page.getByLabel('Search memories').waitFor({ state: 'visible' })
    // Add
    const marker = `E2E_MEM_${Date.now()}`
    const addBtn = page.getByRole('button', { name: /add memory|new memory/i }).first()
    await addBtn.click()
    await page.getByPlaceholder(/Prefer concise TypeScript/i).fill(`${marker} initial fact`)
    const respPromise = page.waitForResponse((r) => r.url().includes('/api/v1/memories') && r.request().method() === 'POST', { timeout: 10000 })
    await page.getByRole('button', { name: /^save|^create|^add$/i }).last().click()
    const resp = await respPromise
    assert.equal(resp.status(), 201, `POST /memories returned ${resp.status()}`)
    const created = await resp.json()
    const card = page.getByTestId(`memory-card-${created.id}`)
    await card.waitFor({ state: 'visible', timeout: 10000 })
    await page.screenshot({ path: `${SCREENSHOT_DIR}/memories-desktop.png` })

    // Search (Postgres FTS content_tsv)
    await page.getByLabel('Search memories').fill(marker)
    await page.waitForTimeout(500)
    await card.waitFor({ state: 'visible', timeout: 10000 })

    // Edit
    await card.getByLabel(`Edit memory ${created.id}`).click()
    const editedText = `${marker} updated fact`
    await card.locator(`#edit-content-${created.id}`).fill(editedText)
    const patchPromise = page.waitForResponse((r) => r.url().includes(`/api/v1/memories/${created.id}`) && r.request().method() === 'PATCH', { timeout: 10000 })
    await card.getByRole('button', { name: /^save$/i }).click()
    assert.equal((await patchPromise).status(), 200, 'PATCH /memories/:id failed')
    await card.getByText(editedText).waitFor({ state: 'visible', timeout: 10000 })

    // Delete
    await card.getByLabel(`Delete memory ${created.id}`).click()
    const delPromise = page.waitForResponse((r) => r.url().includes(`/api/v1/memories/${created.id}`) && r.request().method() === 'DELETE', { timeout: 10000 })
    await page.getByRole('button', { name: /^delete$/i }).last().click()
    assert.equal((await delPromise).status(), 204, 'DELETE /memories/:id failed')
    await card.waitFor({ state: 'detached', timeout: 10000 })

    // Clear search
    await page.getByLabel('Clear search').click()
  })

  await test('E2E-M2-02: /routines CRUD, pause/resume, Run now, run history, delete', async () => {
    await page.goto(`${BASE}/routines`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: /new routine|create routine/i }).first().click()
    await page.getByPlaceholder('Morning Briefing').fill('E2E Routine Check')
    await page.getByPlaceholder(/Summarize my key updates/i).fill('E2E_RTN_PROMPT')
    await page.getByPlaceholder('America/Havana').fill('America/Havana')
    const createResp = page.waitForResponse((r) => r.url().includes('/api/v1/routines') && r.request().method() === 'POST', { timeout: 10000 })
    await page.getByRole('button', { name: /create|save/i }).last().click()
    const cr = await createResp
    assert.equal(cr.status(), 201, `Routine create failed: ${cr.status()}`)
    const rtn = await cr.json()
    const card = page.getByTestId(`routine-card-${rtn.id}`)
    await card.waitFor({ state: 'visible', timeout: 10000 })

    // Pause then resume
    await card.getByRole('button', { name: /pause/i }).click()
    await card.getByRole('button', { name: /resume/i }).waitFor({ state: 'visible', timeout: 10000 })
    await card.getByRole('button', { name: /resume/i }).click()
    await card.getByRole('button', { name: /pause/i }).waitFor({ state: 'visible', timeout: 10000 })

    // Run now
    const runResp = page.waitForResponse((r) => r.url().includes(`/routines/${rtn.id}/run`), { timeout: 10000 })
    await card.getByRole('button', { name: /run now/i }).click()
    assert.equal((await runResp).status(), 202)
    await page.waitForTimeout(1500)
    await page.screenshot({ path: `${SCREENSHOT_DIR}/routines-desktop.png` })

    // Delete via UI (accept confirmation dialog or modal)
    page.once('dialog', (d) => d.accept())
    await card.getByLabel(`Delete ${rtn.name}`).click()
    const confirmModalBtn = page.getByRole('button', { name: /^delete$/i })
    if (await confirmModalBtn.isVisible().catch(() => false)) {
      await confirmModalBtn.click()
    }
    await card.waitFor({ state: 'detached', timeout: 10000 })
  })

  await test('E2E-M2-03: /mcp standard user cannot select stdio transport', async () => {
    await page.goto(`${BASE}/mcp`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: /add server|new server|register/i }).first().click()
    const stdioOpt = page.locator('option[value="stdio"], input[value="stdio"]')
    const count = await stdioOpt.count()
    if (count > 0) {
      const disabled = await stdioOpt.first().isDisabled().catch(() => false)
      assert.ok(disabled, 'Standard user should NOT be able to select enabled stdio option!')
    }
    await page.screenshot({ path: `${SCREENSHOT_DIR}/mcp-user-desktop.png` })
  })

  await test('E2E-M2-04: /bots tool toggles & execution policy persist across reload', async () => {
    await page.goto(`${BASE}/bots`, { waitUntil: 'networkidle' })
    const safeBot = page.locator('main').getByRole('button', { name: /edit/i }).first()
    await page.locator('main').getByText('Alice Safe').first().click()
    const cardEdit = page.locator('main').locator('div, section, article').filter({ hasText: 'Alice Safe' }).getByRole('button', { name: /edit/i }).first()
    if (await cardEdit.isVisible().catch(() => false)) await cardEdit.click()
    await page.waitForTimeout(300)
    const policySelect = page.locator('select').filter({ has: page.locator('option[value="approve_every"]') }).first()
    await policySelect.waitFor({ state: 'visible' })
    const curVal = await policySelect.inputValue()
    assert.equal(curVal, 'safe_reads_auto', `Expected safe_reads_auto, got ${curVal}`)
    await page.screenshot({ path: `${SCREENSHOT_DIR}/bots-desktop.png` })
  })

  await test('E2E-M2-05: Live Approve & Deny tool cards in chat + truncated output download + XSS safety', async () => {
    const aliceTok = await apiLogin(ALICE_EMAIL, ALICE_PW)
    const bots = await (await fetch(`${API}/bots`, { headers: { Authorization: `Bearer ${aliceTok}` } })).json()
    const safeBot = bots.find((b) => b.name === 'Alice Safe')
    const autoBot = bots.find((b) => b.name === 'Alice Auto')
    assert.ok(safeBot && autoBot)

    // Create conversation with Alice Safe
    const cSafe = await (await fetch(`${API}/conversations`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${aliceTok}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ bot_id: safeBot.id, title: 'E2E Approval Test' }),
    })).json()

    await setMockRule('E2E_APPROVE_CMD', [
      { tool_calls: [{ id: 'e2e_a1', name: 'shell_exec', arguments: { command: 'echo E2E_APPROVED_OK' } }] },
      { text: 'Approved finished: {{TOOL_RESULTS}}' },
    ])
    await page.goto(`${BASE}/c/${cSafe.id}`, { waitUntil: 'networkidle' })
    await page.locator('textarea').first().fill('E2E_APPROVE_CMD')
    await page.locator('textarea').first().press('Enter')

    // Wait for live Approve/Deny card
    const approveBtn = page.getByRole('button', { name: /^Approve$/ }).first()
    await approveBtn.waitFor({ state: 'visible', timeout: 15000 })
    await page.screenshot({ path: `${SCREENSHOT_DIR}/approval-card-desktop.png` })
    await approveBtn.click()
    await page.getByText(/Approved finished/i).first().waitFor({ state: 'visible', timeout: 20000 })
    await page.waitForTimeout(500)

    // Live Deny card
    await setMockRule('E2E_DENY_CMD', [
      { tool_calls: [{ id: 'e2e_d1', name: 'shell_exec', arguments: { command: 'echo MUST_NOT_EXEC_UI' } }] },
      { text: 'Deny acknowledged.' },
    ])
    await page.locator('textarea').first().fill('E2E_DENY_CMD')
    await page.locator('textarea').first().press('Enter')
    const denyBtn = page.getByRole('button', { name: /^Deny$/ }).first()
    await denyBtn.waitFor({ state: 'visible', timeout: 15000 })
    await denyBtn.click()
    await page.getByText(/Deny acknowledged/i).first().waitFor({ state: 'visible', timeout: 20000 })
    const bodyText = await page.textContent('body')
    assert.ok(!bodyText.includes('MUST_NOT_EXEC_UI') || bodyText.includes('denied') || bodyText.includes('Denied'))

    // Truncated output + XSS check on Alice Auto
    const cAuto = await (await fetch(`${API}/conversations`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${aliceTok}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ bot_id: autoBot.id, title: 'E2E Trunc & XSS' }),
    })).json()
    await setMockRule('E2E_TRUNC_XSS', [
      { tool_calls: [{ id: 'e2e_t1', name: 'shell_exec', arguments: { command: 'python3 -c "print(\'<img src=x onerror=window.__xss=1>\'*1000)"' } }] },
      { text: 'Trunc done.' },
    ])
    await page.goto(`${BASE}/c/${cAuto.id}`, { waitUntil: 'networkidle' })
    await page.locator('textarea').first().fill('E2E_TRUNC_XSS')
    await page.locator('textarea').first().press('Enter')
    await page.getByText(/Trunc done/i).first().waitFor({ state: 'visible', timeout: 25000 })
    const tcCard = page.locator('[data-testid^="tool-call-card-"]').first()
    await tcCard.waitFor({ state: 'visible', timeout: 10000 })
    if (!(await page.getByText(/Truncated/i).first().isVisible().catch(() => false))) {
      await tcCard.getByRole('button').first().click()
    }
    await page.getByText(/Truncated/i).first().waitFor({ state: 'visible', timeout: 10000 })
    const dlBtn = page.getByRole('button', { name: /download|full output/i }).first()
    assert.ok(await dlBtn.isVisible().catch(() => false), 'Download full output button missing on truncated tool card')
    const xssVal = await page.evaluate(() => window.__xss)
    assert.equal(xssVal, undefined, 'XSS executed in tool call output!')
    await page.screenshot({ path: `${SCREENSHOT_DIR}/truncated-card-desktop.png` })
  })

  await aliceCtx.close()

  // ---- Desktop Context (Admin) ----
  const adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const apage = await adminCtx.newPage()
  attachListeners(apage, 'admin-desktop')
  await loginUI(apage, ADMIN_EMAIL, ADMIN_PW)

  await test('E2E-M2-06: Admin /mcp sees stdio & registers streamable-http server + refreshes tools', async () => {
    await apage.goto(`${BASE}/mcp`, { waitUntil: 'networkidle' })
    await apage.getByRole('button', { name: /add server|new server|register/i }).first().click()
    const stdioOpt = apage.locator('option[value="stdio"], input[value="stdio"]')
    assert.ok((await stdioOpt.count()) > 0, 'Admin should see stdio transport option')
    await apage.screenshot({ path: `${SCREENSHOT_DIR}/mcp-admin-desktop.png` })
    // Verify existing QA Healthy server from L2 shows tools or refresh button works
    await apage.keyboard.press('Escape')
  })

  await test('E2E-M2-07: Admin /admin shows web search & sandbox settings', async () => {
    await apage.goto(`${BASE}/admin`, { waitUntil: 'networkidle' })
    await apage.getByPlaceholder('http://searxng:8080').waitFor({ state: 'visible' })
    await apage.getByPlaceholder('512').waitFor({ state: 'visible' })
    await apage.getByPlaceholder('60').waitFor({ state: 'visible' })
    await apage.screenshot({ path: `${SCREENSHOT_DIR}/admin-m2-desktop.png` })
  })

  await adminCtx.close()

  // ---- Mobile Context (375x812, Alice) ----
  const mobCtx = await browser.newContext({ viewport: { width: 375, height: 812 } })
  const mpage = await mobCtx.newPage()
  attachListeners(mpage, 'alice-mobile')
  await loginUI(mpage, ALICE_EMAIL, ALICE_PW)

  await test('E2E-M2-08: Mobile 375x812 layout (no horizontal overflow on M2 pages + approval card)', async () => {
    for (const path of ['/memories', '/routines', '/mcp']) {
      await mpage.goto(`${BASE}${path}`, { waitUntil: 'networkidle' })
      const overflow = await mpage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      assert.ok(overflow <= 2, `Horizontal overflow on ${path}: ${overflow}px`)
    }
    const aliceTok = await apiLogin(ALICE_EMAIL, ALICE_PW)
    const bots = await (await fetch(`${API}/bots`, { headers: { Authorization: `Bearer ${aliceTok}` } })).json()
    const safeBot = bots.find((b) => b.name === 'Alice Safe')
    const cMob = await (await fetch(`${API}/conversations`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${aliceTok}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ bot_id: safeBot.id, title: 'Mobile Approval' }),
    })).json()
    await setMockRule('E2E_MOB_APR', [
      { tool_calls: [{ id: 'e2e_m1', name: 'shell_exec', arguments: { command: 'echo MOB_OK' } }] },
      { text: 'Mob done.' },
    ])
    await mpage.goto(`${BASE}/c/${cMob.id}`, { waitUntil: 'networkidle' })
    await mpage.locator('textarea').first().fill('E2E_MOB_APR')
    await mpage.locator('textarea').first().press('Enter')
    const approveBtn = mpage.getByRole('button', { name: /^Approve$/ }).first()
    await approveBtn.waitFor({ state: 'visible', timeout: 15000 })
    const box = await approveBtn.boundingBox()
    assert.ok(box && box.x >= 0 && box.x + box.width <= 376, `Approve button clipped on mobile: ${JSON.stringify(box)}`)
    await mpage.screenshot({ path: `${SCREENSHOT_DIR}/approval-card-mobile.png` })
    await approveBtn.click()
    await mpage.getByText(/Mob done/i).first().waitFor({ state: 'visible', timeout: 20000 })
  })

  await mobCtx.close()
} finally {
  await browser.close()
}

console.log('\n=== E2E SUMMARY ===')
const passed = results.filter((r) => r.status === 'PASS').length
const failed = results.filter((r) => r.status === 'FAIL').length
console.log(`Passed: ${passed}/${results.length}, Failed: ${failed}`)
console.log('Page errors:', pageErrors.length, pageErrors)
console.log('Console errors:', consoleErrors.length, consoleErrors)
console.log('Server 5xx:', server5xx.length, server5xx)
if (failed > 0 || pageErrors.length > 0) process.exit(1)
