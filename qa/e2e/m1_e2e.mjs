/**
 * AnyBot Milestone 1 — Live Playwright E2E & PWA Verification Suite.
 *
 * Runs against the live Nginx + FastAPI + Postgres 16 + Redis 7 + mock-llm stack.
 * Usage:
 *   QA_BASE_URL=http://127.0.0.1:18080 \
 *   QA_MOCK_LLM_INTERNAL=http://mock-llm:18999 \
 *   QA_COMPOSE_CMD="sudo -n docker compose ..." \
 *   node qa/e2e/m1_e2e.mjs
 */

import { chromium } from 'playwright-core'
import { execSync } from 'node:child_process'
import { writeFileSync, mkdirSync } from 'node:fs'
import assert from 'node:assert/strict'

const BASE = (process.env.QA_BASE_URL || 'http://127.0.0.1:18080').replace(/\/$/, '')
const MOCK_INT = (process.env.QA_MOCK_LLM_INTERNAL || 'http://mock-llm:18999').replace(/\/$/, '')
const COMPOSE = process.env.QA_COMPOSE_CMD || ''
const SCREENSHOT_DIR = process.env.QA_SCREENSHOT_DIR || '/tmp/anybot-qa-screenshots'
const CHROME_PATH = process.env.CHROME_PATH || '/usr/bin/google-chrome'

mkdirSync(SCREENSHOT_DIR, { recursive: true })

function psql(sql) {
  if (!COMPOSE) throw new Error('QA_COMPOSE_CMD required for DB seed step')
  const safe = sql.replaceAll('"', '\\"')
  return execSync(`${COMPOSE} exec -T postgres psql -U anybot -d anybot -tAc "${safe}"`, {
    encoding: 'utf8',
  }).trim()
}

function resetStack() {
  if (!COMPOSE) return
  execSync(
    `${COMPOSE} exec -T postgres psql -U anybot -d anybot -c "TRUNCATE TABLE files, messages, conversations, bots, llm_providers, refresh_tokens, users CASCADE; INSERT INTO app_settings (key, value) VALUES ('allow_registration', 'false'::jsonb), ('max_upload_bytes', '26214400'::jsonb), ('allow_user_local_providers', 'false'::jsonb) ON CONFLICT (key) DO NOTHING;"`,
    { stdio: 'pipe' }
  )
  execSync(`${COMPOSE} exec -T redis redis-cli FLUSHDB`, { stdio: 'pipe' })
}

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
    console.log(`FAIL  ${name} (${ms}ms): ${err?.message || err}`)
  }
}

resetStack()

const browser = await chromium.launch({
  executablePath: CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
})

const consoleErrors = []
const pageErrors = []
const failedApiResponses = []
let allowOfflineErrors = false

const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  permissions: ['clipboard-read', 'clipboard-write'],
})
const page = await ctx.newPage()
page.setDefaultTimeout(15000)

page.on('console', (msg) => {
  if (msg.type() === 'error' && !allowOfflineErrors) {
    consoleErrors.push(msg.text())
  }
})
page.on('pageerror', (err) => {
  if (!allowOfflineErrors) pageErrors.push(err.message)
})
page.on('response', (resp) => {
  if (resp.url().includes('/api/') && resp.status() >= 500 && !allowOfflineErrors) {
    failedApiResponses.push(`${resp.status()} ${resp.url()}`)
  }
})

let providerId = ''
let convId = ''

// 1. PWA Manifest, Icons & Service Worker (AC-6.1)
await test('PWA-01: manifest.webmanifest valid & all icons HTTP 200', async () => {
  const res = await fetch(`${BASE}/manifest.webmanifest`)
  assert.equal(res.status, 200)
  const manifest = await res.json()
  assert.equal(manifest.name, 'AnyBot')
  assert.equal(manifest.display, 'standalone')
  assert.equal(manifest.start_url, '/')
  assert.ok(Array.isArray(manifest.icons) && manifest.icons.length >= 2)
  for (const icon of manifest.icons) {
    const ir = await fetch(`${BASE}${icon.src}`)
    assert.equal(ir.status, 200, `Icon failed: ${icon.src}`)
    assert.ok((await ir.arrayBuffer()).byteLength > 100)
  }
})

// 2. First-run Setup UI -> Authenticated App (AC-1.1)
await test('E2E-AUTH-01: First-run Setup screen creates admin & lands in chat', async () => {
  await page.goto(BASE, { waitUntil: 'networkidle' })
  await page.waitForURL(/\/setup/)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/01-setup-desktop.png`, fullPage: true })

  await page.locator('input[type="email"]').fill('e2e-admin@example.com')
  const textInputs = page.locator('input[type="text"], input:not([type])')
  await textInputs.first().fill('e2eadmin')
  const pwInputs = page.locator('input[type="password"]')
  const pwCount = await pwInputs.count()
  for (let i = 0; i < pwCount; i++) {
    await pwInputs.nth(i).fill('E2EAdmin!Pass1')
  }
  await page.locator('button[type="submit"]').click()
  await page.waitForURL((url) => !url.pathname.includes('/setup'), { timeout: 15000 })
  await page.waitForLoadState('networkidle')
  await page.getByText('AnyBot').first().waitFor({ state: 'visible', timeout: 10000 })
  const body = await page.textContent('body')
  assert.ok(body && body.length > 10)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/02-chat-empty-desktop.png`, fullPage: true })
})

// 3. Service Worker registered & /api/ NOT cached in CacheStorage (AC-6.1)
await test('PWA-02: Service Worker active & zero /api/ entries in CacheStorage', async () => {
  const swInfo = await page.evaluate(async () => {
    if (!('serviceWorker' in navigator)) return { supported: false }
    const reg = await navigator.serviceWorker.ready
    const keys = await caches.keys()
    const apiEntries = []
    for (const k of keys) {
      const cache = await caches.open(k)
      const reqs = await cache.keys()
      for (const r of reqs) {
        if (r.url.includes('/api/')) apiEntries.push(r.url)
      }
    }
    return {
      supported: true,
      active: Boolean(reg.active),
      scope: reg.scope,
      cacheNames: keys,
      apiEntries,
    }
  })
  assert.equal(swInfo.supported, true)
  assert.equal(swInfo.active, true, 'SW not active')
  assert.equal(swInfo.apiEntries.length, 0, `SW cached /api/ URLs: ${swInfo.apiEntries.join(', ')}`)
})

// 4. Theme toggle & persistence across reload (AC-6.3)
await test('E2E-THEME-01: Light/Dark theme toggle persists across reload', async () => {
  const getTheme = () =>
    page.evaluate(() => ({
      cls: document.documentElement.className,
      attr: document.documentElement.getAttribute('data-theme'),
      stored: localStorage.getItem('anybot-ui') || localStorage.getItem('theme') || JSON.stringify({ ...localStorage }),
      bg: getComputedStyle(document.body).backgroundColor,
    }))
  const before = await getTheme()
  const toggleBtn = page.getByRole('button', { name: /theme|dark|light|system/i }).first()
  await toggleBtn.click()
  await page.waitForTimeout(200)
  const mid = await getTheme()
  if (mid.cls === before.cls && mid.bg === before.bg && mid.attr === before.attr) {
    await toggleBtn.click()
    await page.waitForTimeout(200)
  }
  const after = await getTheme()
  assert.notEqual(
    JSON.stringify({ cls: before.cls, attr: before.attr, bg: before.bg }),
    JSON.stringify({ cls: after.cls, attr: after.attr, bg: after.bg }),
    'Theme toggle did not change DOM theme/background'
  )
  await page.reload({ waitUntil: 'networkidle' })
  const reloaded = await getTheme()
  assert.equal(reloaded.bg, after.bg, 'Theme did not persist across reload')
})

// 5. Desktop viewport overflow check (AC-6.2)
await test('E2E-RESP-01: Desktop (1440x900) has no horizontal overflow', async () => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.waitForTimeout(150)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert.ok(overflow <= 1, `Desktop horizontal overflow: ${overflow}px`)
})

// 6. Providers UI: add mock-llm OpenAI-compatible provider, mask key, Test Connection (AC-2.1..2.3)
await test('E2E-PROV-01: Add provider via UI, secret masked, Test Connection succeeds', async () => {
  await page.goto(`${BASE}/providers`, { waitUntil: 'networkidle' })
  await page.screenshot({ path: `${SCREENSHOT_DIR}/03-providers-desktop.png`, fullPage: true })
  const addBtn = page.getByRole('button', { name: /add provider|new provider/i }).first()
  await addBtn.click()

  const dialog = page.locator('[role="dialog"], form').first()
  // Fill Name
  await page.getByLabel(/display name/i).fill('E2E Mock OpenAI')
  // Select type openai-compatible
  const typeSel = page.getByLabel(/provider type/i)
  if (await typeSel.count()) {
    await typeSel.selectOption('openai-compatible')
  }
  // Fill base URL
  await page.getByLabel(/base url/i).fill(`${MOCK_INT}/v1`)
  // Fill API key
  await page.getByLabel(/api key/i).fill('sk-e2e-secret-5555')
  // Select scope = server if present
  const scopeSel = page.getByLabel(/visibility scope/i)
  if (await scopeSel.count()) {
    await scopeSel.selectOption('server')
  }

  await page.getByRole('button', { name: /^save|^create|add provider$/i }).last().click()
  await page.waitForTimeout(800)
  const domText = await page.textContent('body')
  assert.ok(domText.includes('E2E Mock OpenAI'), 'Provider not listed after save')
  assert.ok(!domText.includes('sk-e2e-secret-5555'), 'RAW API KEY EXPOSED IN DOM!')

  // Click Test Connection
  const testBtn = page.getByRole('button', { name: /test/i }).first()
  await testBtn.click()
  await page.waitForTimeout(1000)
  const afterTest = await page.textContent('body')
  assert.ok(/gpt-4o-mock|connected|ok|models/i.test(afterTest), `Test connection feedback missing: ${afterTest.slice(0, 300)}`)

  providerId = psql("SELECT id FROM llm_providers WHERE name = 'E2E Mock OpenAI' LIMIT 1;")
  assert.ok(providerId, 'Provider row not found in Postgres')
})

// 7. Bots UI: create custom bot bound to E2E Mock OpenAI (AC-3.1)
await test('E2E-BOT-01: Create custom bot via UI', async () => {
  await page.goto(`${BASE}/bots`, { waitUntil: 'networkidle' })
  await page.screenshot({ path: `${SCREENSHOT_DIR}/04-bots-desktop.png`, fullPage: true })
  await page.getByRole('button', { name: /new bot|create bot|add bot/i }).first().click()
  await page.getByLabel(/^name/i).fill('E2E Helper Bot')

  const provSel = page.getByLabel(/provider/i)
  if (await provSel.count()) {
    await provSel.selectOption(providerId)
  }
  await page.waitForTimeout(500)
  const modelInput = page.getByLabel(/model/i)
  if (await modelInput.count()) {
    const tag = await modelInput.first().evaluate((el) => el.tagName.toLowerCase())
    if (tag === 'select') {
      await modelInput.first().selectOption('gpt-4o-mock')
    } else {
      await modelInput.first().fill('gpt-4o-mock')
    }
  }
  const sysPrompt = page.getByLabel(/system prompt/i)
  if (await sysPrompt.count()) {
    await sysPrompt.fill('You are an E2E test assistant.')
  }
  await page.getByRole('button', { name: /^save|^create|create bot$/i }).last().click()
  await page.waitForTimeout(800)
  const body = await page.textContent('body')
  assert.ok(body.includes('E2E Helper Bot'), 'Bot not visible after creation')
})

// 8. Chat SSE + Markdown + syntax highlighting + Copy button (AC-4.1..4.3)
await test('E2E-CHAT-01: Send [markdown] message, verify streaming Markdown & code copy', async () => {
  await page.goto(BASE, { waitUntil: 'networkidle' })
  // Select E2E Helper Bot FIRST, then click New chat
  const botId = psql("SELECT id FROM bots WHERE name = 'E2E Helper Bot' LIMIT 1;")
  const botSelect = page.locator('aside select, nav select, select').first()
  await botSelect.selectOption(botId)
  await page.waitForTimeout(200)
  const newChatBtn = page.getByRole('button', { name: /new chat|new conversation/i }).first()
  if (await newChatBtn.count()) await newChatBtn.click()
  await page.waitForTimeout(400)

  // Ensure default bot also has our provider if needed via DB? No — test UI selector first!
  // Fallback: update default bot only if composer says no provider configured
  const bodyPre = await page.textContent('body')
  if (/no provider|configure a provider/i.test(bodyPre)) {
    throw new Error('UI did not select bot with configured provider')
  }

  const textarea = page.locator('textarea').first()
  await textarea.fill('[markdown] show me formatting')
  await textarea.press('Enter')

  // Wait for rendered Markdown heading, table, and fenced code block
  await page.waitForSelector('h1:has-text("QA Markdown Test"), h2:has-text("QA Markdown Test")', { timeout: 15000 })
  await page.waitForSelector('table', { timeout: 10000 })
  await page.waitForSelector('pre code', { timeout: 10000 })
  const codeText = await page.locator('pre code').first().textContent()
  assert.ok(codeText.includes('def greet'), `Code block missing content: ${codeText}`)

  // Click Copy button on code block
  const copyBtn = page.getByRole('button', { name: /copy/i }).first()
  await copyBtn.click()
  await page.waitForTimeout(200)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/05-chat-markdown-desktop.png`, fullPage: true })

  // Capture active conversation id from URL
  const u = new URL(page.url())
  const m = u.pathname.match(/\/c\/([0-9a-f-]+)/i)
  convId = m ? m[1] : psql("SELECT id FROM conversations ORDER BY created_at DESC LIMIT 1;")
  if (!m) {
    console.log('  [NOTE] URL remained', u.pathname, 'after starting chat (expected /c/:id)')
  }
  assert.ok(convId, 'Could not determine conversation ID')
})

// 9. File upload via composer UI (AC-5.1)
await test('E2E-FILE-01: Upload TXT file via composer & send message', async () => {
  const tmpFile = '/tmp/anybot-e2e-upload.txt'
  writeFileSync(tmpFile, 'E2E-UPLOAD-MARKER-3344')
  const fileInput = page.locator('input[type="file"]').first()
  await fileInput.setInputFiles(tmpFile)
  await page.waitForTimeout(800)
  const body = await page.textContent('body')
  assert.ok(body.includes('anybot-e2e-upload.txt'), 'Uploaded file chip not shown')
  const textarea = page.locator('textarea').first()
  await textarea.fill('please inspect attached file')
  await textarea.press('Enter')
  await page.waitForTimeout(1500)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/06-chat-upload-desktop.png`, fullPage: true })
})

// 10. Stop generating button cancels slow stream & persists partial text (AC-4.2)
await test('E2E-CHAT-02: Stop button cancels [slow] stream & persists partial reply', async () => {
  const textarea = page.locator('textarea').first()
  await textarea.fill('[slow] count to fifty')
  await textarea.press('Enter')

  const stopBtn = page.getByRole('button', { name: /stop/i }).first()
  await stopBtn.waitFor({ state: 'visible', timeout: 8000 })
  await page.waitForTimeout(900)
  await stopBtn.click()
  await page.waitForTimeout(1000)

  const afterStop = await page.textContent('body')
  assert.ok(afterStop.includes('tok1'), 'No partial streamed token visible')
  assert.ok(!afterStop.includes('tok49'), 'Stream did not stop cleanly')

  // Reload and confirm partial response persisted
  await page.reload({ waitUntil: 'networkidle' })
  const afterReload = await page.textContent('body')
  assert.ok(afterReload.includes('tok1'), 'Stopped partial reply did not persist across reload')
})

// 11. QA-seeded tool-call card renders & expands cleanly (AC-4.4, §13.1)
await test('E2E-TOOL-01: Seeded tool_calls JSONB renders collapsible card', async () => {
  const userId = psql("SELECT id FROM users WHERE email = 'e2e-admin@example.com' LIMIT 1;")
  const maxSeq = Number(psql(`SELECT COALESCE(MAX(seq), 0) FROM messages WHERE conversation_id = '${convId}';`))
  const tcJson = JSON.stringify([
    { id: 'tc_e2e_1', name: 'web_search', arguments: { query: 'anybot e2e' }, status: 'done', output: '3 hits found' },
  ])
  psql(
    `INSERT INTO messages (conversation_id, user_id, role, content, status, tool_calls, seq) VALUES ('${convId}', '${userId}', 'assistant', 'Done searching.', 'complete', '${tcJson}'::jsonb, ${maxSeq + 1});`
  )
  await page.reload({ waitUntil: 'networkidle' })
  const cardBtn = page.getByText(/web_search/i).first()
  await cardBtn.waitFor({ state: 'visible', timeout: 10000 })
  await cardBtn.click()
  await page.waitForTimeout(250)
  const expanded = await page.textContent('body')
  assert.ok(expanded.includes('anybot e2e') && expanded.includes('3 hits found'), 'Expanded tool-call card missing args/output')
  await page.screenshot({ path: `${SCREENSHOT_DIR}/07-chat-toolcard-desktop.png`, fullPage: true })
})

// 12. Offline banner & reconnect (AC-6.4)
await test('E2E-OFFLINE-01: Offline banner shown when offline and clears on reconnect', async () => {
  allowOfflineErrors = true
  await ctx.setOffline(true)
  await page.evaluate(() => window.dispatchEvent(new Event('offline')))
  await page.waitForTimeout(400)
  const offBody = await page.textContent('body')
  assert.ok(/offline|reconnect|connection lost|no connection/i.test(offBody), `Offline banner not shown: ${offBody.slice(0, 300)}`)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/08-offline-banner.png`, fullPage: true })

  await ctx.setOffline(false)
  await page.evaluate(() => window.dispatchEvent(new Event('online')))
  await page.waitForTimeout(800)
  const onBody = await page.textContent('body')
  assert.ok(onBody.includes('Done searching.'), 'Messages missing after reconnect')
  allowOfflineErrors = false
})

// 13. Mobile viewport (375x812) responsive check (AC-6.2)
await test('E2E-RESP-02: Mobile (375x812) has no horizontal overflow & drawer works', async () => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.waitForTimeout(300)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert.ok(overflow <= 1, `Mobile horizontal overflow: ${overflow}px`)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/09-chat-mobile.png`, fullPage: true })
  const menuBtn = page.getByRole('button', { name: /menu|sidebar|navigation/i }).first()
  if (await menuBtn.count()) {
    await menuBtn.click()
    await page.waitForTimeout(250)
    await page.screenshot({ path: `${SCREENSHOT_DIR}/10-mobile-drawer.png`, fullPage: true })
  }
})

// ---- Re-verification regression checks (BUG-003 .. BUG-006) ----
const BOT_SELECT = 'select[aria-label="Select bot for new conversation"]'
const headerTitle = async () => (await page.locator('header h1, h1').first().textContent())?.trim() || ''
const convIdFromUrl = () => {
  const m = new URL(page.url()).pathname.match(/\/c\/([0-9a-f-]+)/i)
  return m ? m[1] : ''
}
async function sparklesTextHits() {
  return page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const hits = []
    let n
    while ((n = walker.nextNode())) if (/sparkles/i.test(n.nodeValue || '')) hits.push((n.nodeValue || '').trim())
    for (const o of document.querySelectorAll('option')) if (/sparkles/i.test(o.textContent || '')) hits.push('option:' + o.textContent)
    return hits
  })
}
async function avatarInfo() {
  return page.evaluate(() =>
    [...document.querySelectorAll('[data-testid="bot-avatar"]')].map((a) => {
      const svg = a.querySelector('svg')
      const box = a.getBoundingClientRect()
      return {
        kind: a.getAttribute('data-avatar-kind'),
        svgCount: a.querySelectorAll('svg').length,
        svgClass: svg ? svg.getAttribute('class') || '' : '',
        text: (a.textContent || '').trim(),
        w: Math.round(box.width),
        h: Math.round(box.height),
        overflow: a.scrollWidth > a.clientWidth + 1 || a.scrollHeight > a.clientHeight + 1,
      }
    })
  )
}

// R1. BUG-003: default AnyBot "sparkles" avatar renders a Lucide SVG, never literal text
await test('REG-BUG-003: AnyBot "sparkles" avatar renders SVG icon, no literal "sparkles" text', async () => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const anybotId = psql("SELECT id FROM bots WHERE name = 'AnyBot' LIMIT 1;")
  const userId = psql("SELECT id FROM users WHERE email = 'e2e-admin@example.com' LIMIT 1;")
  assert.equal(psql(`SELECT avatar_icon FROM bots WHERE id = '${anybotId}';`), 'sparkles', 'Precondition: default bot avatar_icon should be sparkles')
  // Seed an AnyBot conversation with an assistant reply so the chat message avatar is exercised
  const seededConv = psql(
    `INSERT INTO conversations (user_id, bot_id, title, last_message_at) VALUES ('${userId}', '${anybotId}', 'AnyBot avatar check', now()) RETURNING id;`
  ).split('\n')[0].trim()
  psql(
    `INSERT INTO messages (conversation_id, user_id, role, content, seq) VALUES ('${seededConv}', '${userId}', 'assistant', 'Seeded AnyBot reply for avatar check', 1);`
  )

  const seen = {}
  for (const [label, url] of [['sidebar+/bots', `${BASE}/bots`], ['chat messages', `${BASE}/c/${seededConv}`]]) {
    await page.goto(url, { waitUntil: 'networkidle' })
    if (label === 'chat messages') await page.getByText('Seeded AnyBot reply for avatar check').waitFor({ timeout: 10000 })
    const hits = await sparklesTextHits()
    assert.equal(hits.length, 0, `Literal "sparkles" text on ${label}: ${hits.join(' | ')}`)
    const avatars = await avatarInfo()
    assert.ok(avatars.length > 0, `No bot avatars found on ${label}`)
    const iconAvatars = avatars.filter((a) => a.kind === 'icon')
    assert.ok(iconAvatars.length > 0, `AnyBot avatar not rendered as icon on ${label}: ${JSON.stringify(avatars)}`)
    for (const a of iconAvatars) {
      assert.ok(a.svgCount >= 1, `Icon avatar without SVG on ${label}`)
      assert.equal(a.text, '', `Icon avatar contains text "${a.text}" on ${label}`)
      assert.ok(!a.overflow, `Avatar overflows its badge on ${label}`)
    }
    for (const a of avatars) assert.ok(!/sparkles/i.test(a.text), `Avatar text contains sparkles on ${label}`)
    seen[label] = iconAvatars[0]
  }
  // Mobile drawer (sidebar) too
  await page.setViewportSize({ width: 375, height: 812 })
  await page.waitForTimeout(300)
  const menuBtn = page.getByRole('button', { name: /menu|sidebar|navigation/i }).first()
  if (await menuBtn.count()) {
    await menuBtn.click()
    await page.waitForTimeout(300)
  }
  const mobileHits = await sparklesTextHits()
  assert.equal(mobileHits.length, 0, `Literal "sparkles" text in mobile drawer: ${mobileHits.join(' | ')}`)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/11-reg-bug003-anybot-avatar.png`, fullPage: true })
  if (await menuBtn.count()) await page.keyboard.press('Escape').catch(() => {})
  console.log('  [BUG-003] icon avatars:', JSON.stringify(seen))
  await page.setViewportSize({ width: 1440, height: 900 })
})

// R2. BUG-005: switching the sidebar bot on an empty new chat re-targets the conversation
await test('REG-BUG-005: New chat on unconfigured AnyBot, switch sidebar bot, message goes to new bot', async () => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(BASE, { waitUntil: 'networkidle' })
  const anybotId = psql("SELECT id FROM bots WHERE name = 'AnyBot' LIMIT 1;")
  const helperId = psql("SELECT id FROM bots WHERE name = 'E2E Helper Bot' LIMIT 1;")
  assert.equal(psql(`SELECT provider_id IS NULL FROM bots WHERE id = '${anybotId}';`), 't', 'Precondition: AnyBot should have no provider')
  const sel = page.locator(BOT_SELECT)
  await sel.selectOption(anybotId)
  await page.waitForTimeout(300)
  await page.getByRole('button', { name: /new chat/i }).first().click()
  await page.waitForURL(/\/c\//, { timeout: 10000 })
  await page.waitForTimeout(600)
  const draftId = convIdFromUrl()
  assert.equal(psql(`SELECT bot_id FROM conversations WHERE id = '${draftId}';`), anybotId, 'New chat draft not bound to AnyBot')

  await sel.selectOption(helperId)
  await page.waitForFunction(
    ({ sel, helperId }) => document.querySelector(sel)?.value === helperId,
    { sel: BOT_SELECT, helperId },
    { timeout: 5000 }
  )
  await page.waitForTimeout(1200)
  const activeId = convIdFromUrl()
  const activeBot = psql(`SELECT bot_id FROM conversations WHERE id = '${activeId}';`)
  assert.equal(activeBot, helperId, `After switching sidebar bot, open conversation ${activeId} belongs to bot ${activeBot} (expected E2E Helper Bot ${helperId})`)
  assert.equal(await sel.inputValue(), helperId, 'Sidebar selector does not show E2E Helper Bot')

  const marker = 'BUG-005 hello after switching bots'
  const ta = page.locator('textarea').first()
  await ta.fill(marker)
  await ta.press('Enter')
  await page.getByText(`Hello from mock LLM! (echo: ${marker})`).waitFor({ timeout: 15000 })
  const body = await page.textContent('body')
  assert.ok(!/No LLM provider is configured/i.test(body), 'Message was sent to unconfigured AnyBot')
  const rows = psql(
    `SELECT m.role || ':' || c.bot_id FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE m.content LIKE '%${marker}%' ORDER BY m.seq;`
  )
  assert.ok(rows.includes(`user:${helperId}`) && rows.includes(`assistant:${helperId}`), `Message/reply not stored on E2E Helper Bot: ${rows}`)
  assert.ok(!rows.includes(anybotId), `Message stored on AnyBot: ${rows}`)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/12-reg-bug005-bot-switch.png`, fullPage: true })
  console.log('  [BUG-005] draft', draftId, '-> active', activeId, 'rows', rows.replace(/\n/g, ', '))
})

// R3. BUG-006: header updates to auto-title after first message without reload
await test('REG-BUG-006: Chat header updates from "New conversation" to auto-title without reload', async () => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const helperId = psql("SELECT id FROM bots WHERE name = 'E2E Helper Bot' LIMIT 1;")
  const sel = page.locator(BOT_SELECT)
  await sel.selectOption(helperId)
  await page.waitForTimeout(800)
  await page.getByRole('button', { name: /new chat/i }).first().click()
  await page.waitForTimeout(1000)
  const before = await headerTitle()
  assert.equal(before, 'New conversation', `Header before first message was "${before}"`)
  await page.evaluate(() => { window.__qaNoReload = 'kept' })
  const msg = 'BUG-006 auto title check'
  const ta = page.locator('textarea').first()
  await ta.fill(msg)
  await ta.press('Enter')
  await page.waitForFunction(
    () => {
      const h = document.querySelector('h1')
      return h && h.textContent.trim() !== 'New conversation' && h.textContent.trim().length > 0
    },
    null,
    { timeout: 15000 }
  )
  await page.getByText(`Hello from mock LLM! (echo: ${msg})`).waitFor({ timeout: 15000 })
  const after = await headerTitle()
  const marker = await page.evaluate(() => window.__qaNoReload)
  assert.equal(marker, 'kept', 'Page reloaded during the check')
  const id = convIdFromUrl()
  const dbTitle = psql(`SELECT title FROM conversations WHERE id = '${id}';`)
  assert.notEqual(after, 'New conversation')
  assert.equal(after, dbTitle, `Header "${after}" does not match stored auto-title "${dbTitle}"`)
  const sidebar = await page.locator('aside').first().textContent().catch(() => '')
  assert.ok((sidebar || '').includes(dbTitle), 'Sidebar does not show the auto-title')
  await page.screenshot({ path: `${SCREENSHOT_DIR}/13-reg-bug006-header-autotitle.png`, fullPage: true })
  console.log(`  [BUG-006] header "${before}" -> "${after}" (db "${dbTitle}"), no reload`)
})

// R4. BUG-004: mobile composer placeholder not vertically clipped at 375x812
await test('REG-BUG-004: Mobile (375x812) empty composer placeholder fits without clipping', async () => {
  await page.setViewportSize({ width: 375, height: 812 })
  const anybotConv = psql("SELECT c.id FROM conversations c JOIN bots b ON b.id = c.bot_id WHERE b.name = 'AnyBot' AND c.title = 'AnyBot avatar check' LIMIT 1;")
  await page.goto(`${BASE}/c/${anybotConv}`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(400)
  const ta = page.locator('textarea[aria-label="Message input"], textarea').first()
  await ta.fill('')
  const m = await ta.evaluate((el) => {
    const cs = getComputedStyle(el)
    const ctx = document.createElement('canvas').getContext('2d')
    ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`
    const textWidth = ctx.measureText(el.placeholder).width
    const avail = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)
    return {
      placeholder: el.placeholder,
      value: el.value,
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      textWidth: Math.round(textWidth),
      avail: Math.round(avail),
      lineHeight: cs.lineHeight,
    }
  })
  assert.equal(m.value, '', 'Composer not empty')
  assert.ok(m.placeholder.length > 0, 'Placeholder missing')
  assert.ok(!/Shift\+Enter/i.test(m.placeholder), `Placeholder still carries the long Shift+Enter hint: "${m.placeholder}"`)
  assert.ok(m.scrollHeight <= m.clientHeight + 1, `Placeholder vertically clipped: scrollHeight ${m.scrollHeight} > clientHeight ${m.clientHeight}`)
  assert.ok(m.textWidth <= m.avail, `Placeholder wider than textarea: ${m.textWidth}px > ${m.avail}px`)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/14-reg-bug004-mobile-placeholder.png`, fullPage: true })
  console.log('  [BUG-004]', JSON.stringify(m))
  await page.setViewportSize({ width: 1440, height: 900 })
})

// 14. Zero console/page/5xx errors
await test('E2E-CLEAN-01: Zero console errors, page errors, or API 5xx responses', async () => {
  assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join(' | ')}`)
  assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join(' | ')}`)
  assert.equal(failedApiResponses.length, 0, `API 5xx: ${failedApiResponses.join(' | ')}`)
})

await browser.close()

const passed = results.filter((r) => r.status === 'PASS').length
const failed = results.filter((r) => r.status === 'FAIL').length
console.log(`\nSUMMARY: ${passed} passed, ${failed} failed (total ${results.length})`)
if (failed > 0) process.exit(1)
