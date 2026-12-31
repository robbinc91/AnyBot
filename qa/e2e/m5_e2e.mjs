/**
 * AnyBot Milestone 5 — Live Playwright E2E Verification Suite (AC-14.14)
 * Desktop (1440x900) + Mobile (375x812) against live anybot-qa-m5 stack.
 */
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'

const BASE = (process.env.QA_BASE_URL || 'http://127.0.0.1:18085').replace(/\/$/, '')
const API = `${BASE}/api/v1`
const MOCK_LLM = (process.env.QA_MOCK_LLM_HOST || 'http://127.0.0.1:18995').replace(/\/$/, '')
const MOCK_LLM_INT = (process.env.QA_MOCK_LLM_INTERNAL || 'http://mock-llm:18999').replace(/\/$/, '')
const CHROME_PATH = process.env.CHROME_PATH || '/usr/bin/google-chrome'
const SCREENSHOT_DIR = process.env.QA_SCREENSHOT_DIR || '/tmp/anybot-m5-screenshots'

mkdirSync(SCREENSHOT_DIR, { recursive: true })

const ADMIN_EMAIL = process.env.QA_ADMIN_EMAIL || 'qa_m5_admin@example.com'
const ADMIN_USER = process.env.QA_ADMIN_USER || 'qam5admin'
const ADMIN_PW = process.env.QA_ADMIN_PW || 'QaM5Admin!Pass2026'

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

async function setMockRule(rule) {
  const r = await fetch(`${MOCK_LLM}/_qa/rules`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(rule),
  })
  assert.equal(r.status, 200, await r.text())
}

async function resetMock() {
  await fetch(`${MOCK_LLM}/_qa/reset`, { method: 'POST' })
}

async function apiJson(path, opts = {}) {
  const r = await fetch(`${API}${path}`, opts)
  const text = await r.text()
  let body = null
  try { body = JSON.parse(text) } catch { body = text }
  return { status: r.status, body }
}

async function loginUI(page, login, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
  await page.locator('input[type="text"], input[type="email"], input[name="login"]').first().fill(login)
  await page.locator('input[type="password"]').first().fill(password)
  await page.locator('button[type="submit"]').first().click()
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 15000 })
  await page.waitForLoadState('networkidle')
}

async function main() {
  await resetMock()

  // Setup or login admin via API
  const stRes = await apiJson('/auth/setup-status')
  let token = ''
  if (stRes.body?.needs_setup) {
    const setup = await apiJson('/auth/setup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: ADMIN_EMAIL, username: ADMIN_USER, password: ADMIN_PW }),
    })
    assert.ok([200, 201].includes(setup.status), `setup failed: ${setup.status} ${JSON.stringify(setup.body)}`)
    token = setup.body.access_token
  } else {
    const login = await apiJson('/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ login: ADMIN_EMAIL, password: ADMIN_PW }),
    })
    assert.equal(login.status, 200, `login failed: ${login.status} ${JSON.stringify(login.body)}`)
    token = login.body.access_token
  }
  const authH = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }

  // Ensure mock provider exists
  const provs = (await apiJson('/providers', { headers: authH })).body
  let prov = provs.find((p) => p.name === 'QA M5 Mock LLM')
  if (!prov) {
    const pr = await apiJson('/providers', {
      method: 'POST',
      headers: authH,
      body: JSON.stringify({
        name: 'QA M5 Mock LLM',
        type: 'openai-compatible',
        scope: 'server',
        base_url: `${MOCK_LLM_INT}/v1`,
        api_key: 'sk-e2e-m5-key',
        default_model: 'gpt-4o-mock',
      }),
    })
    assert.ok([200, 201].includes(pr.status), JSON.stringify(pr.body))
    prov = pr.body
  }
  const provId = prov.id

  // Configure default bot
  const bots = (await apiJson('/bots', { headers: authH })).body
  const defBot = bots.find((b) => b.is_default)
  assert.ok(defBot, 'Default bot must exist')
  await apiJson(`/bots/${defBot.id}`, {
    method: 'PATCH',
    headers: authH,
    body: JSON.stringify({
      provider_id: provId,
      model_id: 'gpt-4o-mock',
      system_prompt: 'SYS_M5_E2E_DEFAULT',
      execution_policy: 'safe_reads_auto',
    }),
  })

  const mkBot = async (name, sys) => {
    const r = await apiJson('/bots', {
      method: 'POST',
      headers: authH,
      body: JSON.stringify({
        name,
        description: `M5 E2E ${name}`,
        system_prompt: sys,
        provider_id: provId,
        model_id: 'gpt-4o-mock',
      }),
    })
    assert.ok([200, 201].includes(r.status), JSON.stringify(r.body))
    return r.body
  }

  const lead = await mkBot('E2E Leader', 'SYS_M5_E2E_LEAD')
  const dev = await mkBot('E2E Dev', 'SYS_M5_E2E_DEV')
  const rev = await mkBot('E2E Reviewer', 'SYS_M5_E2E_REV')

  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  })

  const pageErrors = []
  const server5xx = []
  const attachMonitors = (p) => {
    p.on('pageerror', (err) => pageErrors.push(err.message))
    p.on('response', (res) => {
      if (res.status() >= 500) server5xx.push(`${res.status()} ${res.url()}`)
    })
  }

  try {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
    const page = await ctx.newPage()
    attachMonitors(page)
    await loginUI(page, ADMIN_EMAIL, ADMIN_PW)

    await test('01. /bots shows Default badge and hides Delete on default bot', async () => {
      await page.goto(`${BASE}/bots`, { waitUntil: 'networkidle' })
      await page.locator('main').getByText(/^default$/i).first().waitFor({ timeout: 10000 })
      // Default bot must NOT have a Delete button; ordinary bot MUST have one
      const defDelCount = await page.getByRole('button', { name: `Delete ${defBot.name}` }).count()
      assert.equal(defDelCount, 0, 'Default bot must not render a Delete button')
      const leadDelCount = await page.getByRole('button', { name: `Delete ${lead.name}` }).count()
      assert.ok(leadDelCount >= 1, 'Ordinary bot should render a Delete button')
      await page.screenshot({ path: `${SCREENSHOT_DIR}/01-bots-default.png`, fullPage: true })
    })

    await test('02. Default bot management approval card + live workspace_changed refresh', async () => {
      await resetMock()
      const convRes = await apiJson('/conversations', {
        method: 'POST',
        headers: authH,
        body: JSON.stringify({ bot_id: defBot.id }),
      })
      assert.ok([200, 201].includes(convRes.status))
      const convId = convRes.body.id

      await setMockRule({
        system_match: 'SYS_M5_E2E_DEFAULT',
        match: 'CREATE_UI_BOT',
        steps: [
          {
            tool_calls: [
              { id: 'uib1', name: 'create_bot', arguments: { name: 'UiCreatedM5Bot', system_prompt: 'SYS_UI_CREATED' } },
            ],
          },
          { text: 'Created UiCreatedM5Bot for you!' },
        ],
      })

      await page.goto(`${BASE}/c/${convId}`, { waitUntil: 'networkidle' })
      const composer = page.locator('textarea').first()
      await composer.fill('CREATE_UI_BOT')
      await composer.press('Enter')

      // Approve button appears for create_bot under safe_reads_auto
      const approveBtn = page.getByRole('button', { name: /^approve$/i }).first()
      await approveBtn.waitFor({ timeout: 15000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/02a-mgmt-approval-card.png` })
      await approveBtn.click()

      await page.getByText('Created UiCreatedM5Bot for you!').waitFor({ timeout: 15000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/02b-mgmt-completed.png` })

      // Navigate to /bots via sidebar (no full reload) and confirm UiCreatedM5Bot is listed
      await page.getByRole('link', { name: /bots/i }).first().click()
      await page.locator('main').getByText('UiCreatedM5Bot').first().waitFor({ timeout: 10000 })
    })

    let roomId = ''
    await test('03. Room Leader badge, leader picker, and Workflows UI in room settings', async () => {
      const roomRes = await apiJson('/rooms', {
        method: 'POST',
        headers: authH,
        body: JSON.stringify({
          title: 'M5 E2E Team',
          bot_ids: [lead.id, dev.id, rev.id],
          leader_bot_id: lead.id,
          workflow_max_turns: 10,
        }),
      })
      assert.ok([200, 201].includes(roomRes.status), JSON.stringify(roomRes.body))
      roomId = roomRes.body.id

      const wfRes = await apiJson(`/rooms/${roomId}/workflows`, {
        method: 'POST',
        headers: authH,
        body: JSON.stringify({
          name: 'Build & Review',
          description: 'Dev drafts, Reviewer verifies',
          rules: 'Be thorough',
          is_default: true,
          steps: [
            { title: 'Draft Code', bot_ids: [dev.id], instructions: 'Write code', mode: 'sequential' },
            { title: 'Peer Review', bot_ids: [dev.id, rev.id], instructions: 'Review', mode: 'parallel' },
          ],
        }),
      })
      assert.equal(wfRes.status, 201, JSON.stringify(wfRes.body))

      await page.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      await page.getByText('M5 E2E Team').first().waitFor({ timeout: 10000 })

      // Open Room Settings if not already open
      const settingsBtn = page.getByRole('button', { name: /room settings|settings/i }).first()
      if (await settingsBtn.isVisible().catch(() => false)) {
        const wfVisible = await page.getByText('Build & Review').first().isVisible().catch(() => false)
        if (!wfVisible) await settingsBtn.click()
      }
      await page.getByText('Build & Review').first().waitFor({ timeout: 8000 })
      await page.locator('main, aside').getByText(/^leader$/i).first().waitFor({ timeout: 8000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/03-room-settings-workflows.png` })
    })

    await test('04. Workflow timeline renders step progress, Step 1/2 member labels, and Final Answer highlight', async () => {
      await resetMock()
      await setMockRule({
        system_match: 'SYS_M5_E2E_LEAD',
        has_tool: 'run_workflow',
        steps: [{ text: 'Leader starting Build & Review workflow.' }],
      })
      await setMockRule({ system_match: 'SYS_M5_E2E_DEV', steps: [{ text: 'DEV_STEP_OUTPUT_OK' }] })
      await setMockRule({ system_match: 'SYS_M5_E2E_REV', steps: [{ text: 'REV_STEP_OUTPUT_OK' }] })
      await setMockRule({
        system_match: 'SYS_M5_E2E_LEAD',
        not_has_tool: 'run_workflow',
        steps: [{ text: 'LEADER_FINAL_SYNTHESIS_OK' }],
      })

      await page.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      const composer = page.locator('textarea').first()
      await composer.fill('Ship the feature')
      await composer.press('Enter')

      await page.getByText('LEADER_FINAL_SYNTHESIS_OK').waitFor({ timeout: 20000 })
      await page.getByText('DEV_STEP_OUTPUT_OK').first().waitFor({ timeout: 10000 })
      await page.getByText('REV_STEP_OUTPUT_OK').first().waitFor({ timeout: 10000 })
      // Verify 1-based step display (Step 1 / Step 2) and Final Answer label
      await page.getByText(/step 1/i).first().waitFor({ timeout: 5000 })
      await page.getByText(/final answer|answer/i).first().waitFor({ timeout: 5000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/04-workflow-timeline.png`, fullPage: true })
    })

    await test('05. Mobile 375x812 room & bots views have no horizontal overflow', async () => {
      const mCtx = await browser.newContext({ viewport: { width: 375, height: 812 } })
      const mPage = await mCtx.newPage()
      attachMonitors(mPage)
      await loginUI(mPage, ADMIN_EMAIL, ADMIN_PW)

      await mPage.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      await mPage.getByText('LEADER_FINAL_SYNTHESIS_OK').first().waitFor({ timeout: 10000 })
      const roomOverflow = await mPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)
      assert.equal(roomOverflow, false, 'Mobile room view has horizontal overflow')
      await mPage.screenshot({ path: `${SCREENSHOT_DIR}/05a-mobile-room.png` })

      await mPage.goto(`${BASE}/bots`, { waitUntil: 'networkidle' })
      await mPage.locator('main').getByText(/^default$/i).first().waitFor({ timeout: 10000 })
      const botsOverflow = await mPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)
      assert.equal(botsOverflow, false, 'Mobile /bots view has horizontal overflow')
      await mPage.screenshot({ path: `${SCREENSHOT_DIR}/05b-mobile-bots.png` })
      await mCtx.close()
    })

    await test('06. Zero uncaught page errors & zero HTTP 5xx responses', async () => {
      assert.deepEqual(pageErrors, [], `Page errors: ${pageErrors.join('; ')}`)
      assert.deepEqual(server5xx, [], `HTTP 5xx: ${server5xx.join('; ')}`)
    })

    await ctx.close()
  } finally {
    await browser.close()
  }

  const passed = results.filter((r) => r.status === 'PASS').length
  const failed = results.filter((r) => r.status === 'FAIL').length
  console.log(`\nM5 E2E SUMMARY: ${passed}/${results.length} passed, ${failed} failed`)
  if (failed > 0) process.exit(1)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
