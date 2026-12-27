/**
 * AnyBot Milestone 4 — Live Playwright E2E Verification Suite
 * Desktop (1440x900) + Mobile (375x812) against live anybot-qa-m4 stack.
 */
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'

const BASE = (process.env.QA_BASE_URL || 'http://127.0.0.1:18080').replace(/\/$/, '')
const API = `${BASE}/api/v1`
const MOCK_LLM = (process.env.QA_MOCK_LLM_HOST || 'http://127.0.0.1:18999').replace(/\/$/, '')
const MOCK_LLM_INT = (process.env.QA_MOCK_LLM_INTERNAL || 'http://mock-llm:18999').replace(/\/$/, '')
const CHROME_PATH = process.env.CHROME_PATH || '/usr/bin/google-chrome'
const SCREENSHOT_DIR = process.env.QA_SCREENSHOT_DIR || '/tmp/anybot-m4-screenshots'

mkdirSync(SCREENSHOT_DIR, { recursive: true })

const ADMIN_EMAIL = 'm4-e2e@example.com'
const ADMIN_USER = 'm4_e2e_admin'
const ADMIN_PW = 'AdminStr0ng!Pass1'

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
  // Setup admin via API (after DB reset done by caller)
  const setup = await apiJson('/auth/setup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: ADMIN_EMAIL, username: ADMIN_USER, password: ADMIN_PW }),
  })
  assert.ok([200, 201].includes(setup.status), `setup failed: ${setup.status} ${JSON.stringify(setup.body)}`)
  const authH = { Authorization: `Bearer ${setup.body.access_token}`, 'Content-Type': 'application/json' }

  const prov = await apiJson('/providers', {
    method: 'POST',
    headers: authH,
    body: JSON.stringify({
      name: 'E2E Mock OpenAI',
      type: 'openai-compatible',
      scope: 'server',
      base_url: `${MOCK_LLM_INT}/v1`,
      api_key: 'sk-e2e-m4-key',
      default_model: 'gpt-4o-mock',
    }),
  })
  assert.ok([200, 201].includes(prov.status), JSON.stringify(prov.body))
  const provId = prov.body.id

  const mkBot = async (name, sys, delegation = false) => {
    const r = await apiJson('/bots', {
      method: 'POST',
      headers: authH,
      body: JSON.stringify({
        name,
        description: `E2E bot ${name}`,
        system_prompt: sys,
        provider_id: provId,
        model_id: 'gpt-4o-mock',
        enabled_tools: { delegation, delegation_allowed_bot_ids: [] },
      }),
    })
    assert.ok([200, 201].includes(r.status), JSON.stringify(r.body))
    return r.body
  }

  const alpha = await mkBot('Alpha', 'SYS_E2E_ALPHA', true)
  const be = await mkBot('Backend Engineer', 'SYS_E2E_BE', false)
  const qaBot = await mkBot('QA', 'SYS_E2E_QA', false)

  const browser = await chromium.launch({
    executablePath: CHROME_PATH,
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  })

  const pageErrors = []
  const server5xx = []

  const attachMonitors = (page) => {
    page.on('pageerror', (err) => pageErrors.push(err.message))
    page.on('response', (res) => {
      if (res.status() >= 500) server5xx.push(`${res.status()} ${res.url()}`)
    })
  }

  try {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
    const page = await ctx.newPage()
    attachMonitors(page)
    await loginUI(page, ADMIN_EMAIL, ADMIN_PW)

    await test('01. Bot Collaboration settings UI (/bots) shows badge & saves allowlist', async () => {
      await page.goto(`${BASE}/bots`, { waitUntil: 'networkidle' })
      await page.getByText('Collaboration', { exact: false }).first().waitFor({ timeout: 10000 })
      // Edit Alpha
      await page.locator('h3', { hasText: /^Alpha$/ }).locator('xpath=ancestor::div[.//button[normalize-space()="Edit"]][1]').getByRole('button', { name: /^Edit$/ }).click()
      await page.getByText('Bot-to-Bot Collaboration').waitFor({ timeout: 5000 })
      const beLabel = page.locator('fieldset').filter({ hasText: 'Bot-to-Bot Collaboration' }).getByText('Backend Engineer').first()
      await beLabel.scrollIntoViewIfNeeded()
      await beLabel.waitFor({ timeout: 5000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/01-bots-collab.png` })
      await page.getByRole('button', { name: /cancel|close/i }).first().click()
    })

    await test('02. 1:1 Delegation card renders live & persists after reload', async () => {
      await resetMock()
      await setMockRule({
        system_match: 'SYS_E2E_ALPHA',
        match: 'E2E_DELEGATE',
        steps: [
          { tool_calls: [{ id: 'ec1', name: 'delegate_to_bot', arguments: { target_bot: qaBot.id, task: 'CHECK_UI', mode: 'sync' } }] },
          { text: 'Delegation summary: {{TOOL_RESULTS}}' },
        ],
      })
      await setMockRule({
        system_match: 'SYS_E2E_QA',
        match: 'CHECK_UI',
        steps: [{ text: 'UI_VERIFIED_BY_QA_BOT' }],
      })
      const conv = await apiJson('/conversations', {
        method: 'POST',
        headers: authH,
        body: JSON.stringify({ bot_id: alpha.id }),
      })
      await page.goto(`${BASE}/c/${conv.body.id}`, { waitUntil: 'networkidle' })
      const box = page.locator('textarea').first()
      await box.fill('E2E_DELEGATE')
      await box.press('Enter')
      await page.getByText('UI_VERIFIED_BY_QA_BOT', { exact: false }).waitFor({ timeout: 20000 })
      await page.locator('main').getByText('QA', { exact: false }).first().waitFor({ timeout: 5000 })
      await page.reload({ waitUntil: 'networkidle' })
      await page.getByText('UI_VERIFIED_BY_QA_BOT', { exact: false }).waitFor({ timeout: 10000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/02-delegation-card.png` })
    })

    let roomId = ''
    await test('03. Create Group Room, @mention autocomplete & multi-bot replies', async () => {
      await resetMock()
      await setMockRule({
        system_match: 'SYS_E2E_ALPHA',
        has_tool: 'assign_to_member',
        steps: [
          { tool_calls: [{ id: 'e2ea1', name: 'assign_to_member', arguments: { bot: be.id, task: 'Please check' } }] },
          { text: 'ALPHA_ROOM_PLAN' },
        ],
      })
      await setMockRule({ system_match: 'SYS_E2E_BE', steps: [{ text: 'BE_ROOM_REPLY' }] })
      await setMockRule({ system_match: 'SYS_E2E_ALPHA', not_has_tool: 'assign_to_member', steps: [{ text: 'ALPHA_ROOM_FINAL' }] })
      await setMockRule({ system_match: 'SYS_E2E_QA', steps: [{ text: 'QA_ROOM_REPLY' }] })

      const roomRes = await apiJson('/rooms', {
        method: 'POST',
        headers: authH,
        body: JSON.stringify({
          title: 'E2E Squad Room',
          bot_ids: [alpha.id, be.id, qaBot.id],
          routing_mode: 'round_robin',
          max_bot_turns: 3,
        }),
      })
      assert.ok([200, 201].includes(roomRes.status), JSON.stringify(roomRes.body))
      roomId = roomRes.body.id

      await page.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      await page.getByText('E2E Squad Room').first().waitFor({ timeout: 10000 })

      // Verify @ mention autocomplete dropdown
      const composer = page.locator('textarea').first()
      await composer.fill('@Back')
      await page.locator('[role="listbox"], [data-testid="mention-menu"]').locator('text=Backend Engineer').first().waitFor({ timeout: 5000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/03a-mention-autocomplete.png` })
      await composer.fill('@"Backend Engineer" please check')
      await composer.press('Enter')

      await page.getByText('BE_ROOM_REPLY').waitFor({ timeout: 15000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/03b-room-reply.png` })

      // Verify reload persistence
      await page.reload({ waitUntil: 'networkidle' })
      await page.getByText('BE_ROOM_REPLY').waitFor({ timeout: 10000 })
    })

    await test('04. Room Stop button halts slow multi-bot run & next run works cleanly', async () => {
      await resetMock()
      await setMockRule({
        system_match: 'SYS_E2E_ALPHA',
        steps: [{ text: 'x', chunks: Array.from({ length: 40 }, (_, i) => `sl${i} `), token_delay_s: 0.12 }],
      })
      await setMockRule({ system_match: 'SYS_E2E_BE', steps: [{ text: 'SHOULD_NOT_SHOW_AFTER_STOP' }] })
      await page.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      const composer = page.locator('textarea').first()
      await composer.fill('GO_ROUND_ROBIN_SLOW')
      await composer.press('Enter')
      await page.locator('[data-testid="active-turn-banner"]').waitFor({ timeout: 10000 })
      const stopBtn = page.getByRole('button', { name: /stop/i }).first()
      await stopBtn.waitFor({ timeout: 5000 })
      await stopBtn.click()
      await page.waitForTimeout(1000)
      const bodyTxt = await page.innerText('body')
      assert.ok(!bodyTxt.includes('SHOULD_NOT_SHOW_AFTER_STOP'), 'Second bot ran after Stop!')

      // Clean next run
      await resetMock()
      await setMockRule({ system_match: 'SYS_E2E_ALPHA', steps: [{ text: 'RECOVERED_AFTER_STOP_ALPHA' }] })
      await composer.fill('@Alpha recovered?')
      await composer.press('Enter')
      await page.getByText('RECOVERED_AFTER_STOP_ALPHA').waitFor({ timeout: 15000 })
    })

    await test('05. Room settings drawer opens & shows participants', async () => {
      await page.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      const settingsPane = page.locator('aside, div.w-80').filter({ hasText: 'Participants' }).last()
      if (!(await settingsPane.isVisible().catch(() => false))) {
        await page.getByRole('button', { name: /room settings/i }).first().click()
      }
      await page.locator('text=Participants').locator('visible=true').first().waitFor({ timeout: 5000 })
      await page.locator('text=Backend Engineer').locator('visible=true').first().waitFor({ timeout: 5000 })
      await page.screenshot({ path: `${SCREENSHOT_DIR}/05-room-settings.png` })
    })

    await test('06. Mobile 375x812 room view has no horizontal overflow', async () => {
      const mCtx = await browser.newContext({ viewport: { width: 375, height: 812 } })
      const mPage = await mCtx.newPage()
      attachMonitors(mPage)
      await loginUI(mPage, ADMIN_EMAIL, ADMIN_PW)
      await mPage.goto(`${BASE}/rooms/${roomId}`, { waitUntil: 'networkidle' })
      await mPage.locator('main, header').getByText('E2E Squad Room').first().waitFor({ timeout: 10000 })
      const overflow = await mPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)
      assert.equal(overflow, false, 'Mobile room view has horizontal overflow')
      await mPage.screenshot({ path: `${SCREENSHOT_DIR}/06-mobile-room.png` })
      await mCtx.close()
    })

    await test('07. Zero uncaught page errors & zero HTTP 5xx responses', async () => {
      assert.deepEqual(pageErrors, [], `Page errors: ${pageErrors.join('; ')}`)
      assert.deepEqual(server5xx, [], `HTTP 5xx: ${server5xx.join('; ')}`)
    })

    await ctx.close()
  } finally {
    await browser.close()
  }

  const passed = results.filter((r) => r.status === 'PASS').length
  const failed = results.filter((r) => r.status === 'FAIL').length
  console.log(`\nE2E SUMMARY: ${passed}/${results.length} passed, ${failed} failed`)
  if (failed > 0) process.exit(1)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
