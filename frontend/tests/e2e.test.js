import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { test } from 'node:test'
import { chromium } from 'playwright-core'
import { repo, testServer } from './server.js'

const password = 'browser-fixture-passphrase'
const timeout = { timeout: 25000 }
const fixture = (name) => join(repo, 'backend', 'tests', 'fixtures', name)

async function register(page, email) {
  await page.getByRole('link', { name: 'Create an account' }).click()
  await page.getByLabel('Email address').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  const valid = await page.locator('.auth-form').evaluate((form) => form.checkValidity())
  assert.ok(valid, 'The registration form should accept the fixture credentials')
  const [response] = await Promise.all([
    page.waitForResponse((reply) => reply.request().method() === 'POST' && new URL(reply.url()).pathname === '/api/auth/register'),
    page.getByRole('button', { name: 'Create account', exact: true }).click(),
  ])
  assert.equal(response.status(), 201)
  await page.getByRole('heading', { name: 'Dashboard', exact: true }).waitFor(timeout)
}

async function screenshot(page, name) {
  const directory = process.env.INSIGHTFORGE_SCREENSHOTS
  if (!directory) return
  await mkdir(directory, { recursive: true })
  await page.screenshot({ path: join(directory, name + '.jpg'), quality: 86, fullPage: true, animations: 'disabled' })
}

test('production analytics workspace against FastAPI', { timeout: 200000 }, async (t) => {
  const origin = await testServer(t)
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE, headless: true })
  t.after(() => browser.close())
  const page = await browser.newPage({ viewport: { width: 1440, height: 1060 }, acceptDownloads: true })
  page.setDefaultTimeout(timeout.timeout)
  const browserErrors = []
  page.on('pageerror', (error) => browserErrors.push(error.message))
  const email = 'demo-' + randomUUID() + '@example.test'
  const link = (name) => page.getByRole('link', { name, exact: true }).first()
  const button = (name) => page.getByRole('button', { name, exact: true }).first()
  const heading = (name) => page.getByRole('heading', { name, exact: true }).first()
  let datasetUrl
  let conversationUrl

  async function step(name, action) {
    let failure
    await t.test(name, async () => {
      try {
        await action()
      } catch (error) {
        failure = error
        t.diagnostic(await page.locator('body').innerText().catch(() => 'Could not read the page'))
        throw error
      }
    })
    if (failure) throw failure
  }

  await step('protected routing and registration', async () => {
    await page.goto(origin + '/datasets')
    await heading('Sign in').waitFor(timeout)
    assert.equal(new URL(page.url()).pathname, '/login')
    await page.goto(origin)
    await heading('See the story in your data.').waitFor(timeout)
    await link('Try the demo').click()
    await button('Orders').click()
    await page.getByText('Orders peaked in Dec at 461.').waitFor(timeout)
    await page.setViewportSize({ width: 390, height: 844 })
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.setViewportSize({ width: 1440, height: 1060 })
    await page.locator('header').getByRole('link', { name: 'Sign in' }).click()
    await heading('Sign in').waitFor(timeout)
    await page.goto(origin)
    await register(page, email)
    await page.locator('.brand[href="/welcome"]').first().click()
    await heading('See the story in your data.').waitFor(timeout)
    await page.locator('header').getByRole('link', { name: 'Open dashboard' }).click()
    await heading('Dashboard').waitFor(timeout)
    await button('Use dark theme').waitFor(timeout)
    assert.equal(await page.getByRole('banner').count(), 0)
    assert.equal(await button('Use dark theme').evaluate((item) => getComputedStyle(item).position), 'fixed')
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light')
    const welcome = page.locator('.welcome-card')
    await welcome.waitFor(timeout)
    const hero = await welcome.evaluate((card) => getComputedStyle(card, '::before').backgroundImage)
    const source = hero.match(/url\("([^"]+)"\)/)?.[1]
    assert.match(source, /analytics-daylight.*\.jpg/)
    assert.ok((await page.request.get(source)).ok(), 'The dashboard artwork should load')
    const layout = card => [card.offsetHeight, card.offsetWidth, getComputedStyle(card.querySelector('h2')).fontFamily,
      getComputedStyle(card, '::before').backgroundPosition]
    const lightLayout = await welcome.evaluate(layout)
    await button('Use dark theme').click()
    await button('Use light theme').waitFor(timeout)
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark')
    assert.deepEqual(await welcome.evaluate(layout), lightLayout)
    const darkHero = await welcome.evaluate(card => getComputedStyle(card, '::before').backgroundImage)
    assert.ok(darkHero.includes(source) && darkHero !== hero, 'Same laptop image with a different contrast overlay')
    const background = await page.locator('.app-shell').evaluate((shell) => getComputedStyle(shell, '::before').backgroundImage)
    assert.ok(background.includes(source))
    await page.emulateMedia({ reducedMotion: 'reduce' })
    assert.equal(await welcome.evaluate((card) => getComputedStyle(card).animationName), 'none')
    await page.emulateMedia({ reducedMotion: 'no-preference' })
    await page.getByRole('navigation', { name: 'Workspace', exact: true }).getByRole('link', { name: 'Settings' }).waitFor(timeout)
    assert.equal(await page.evaluate(() => localStorage.getItem('access_token')), null)
  })

  await step('CSV validation, dataset preview and semantic profile', async () => {
    const input = page.getByLabel('Dataset file').first()
    await input.setInputFiles({ name: 'wrong.json', mimeType: 'application/json', buffer: Buffer.from('{}') })
    await page.getByText('Choose a CSV or XLSX file.').waitFor(timeout)
    await input.setInputFiles(fixture('analytics_climate.csv'))
    await page.waitForURL('**/datasets/*/overview', timeout)
    datasetUrl = page.url()
    await heading('Dataset file').waitFor(timeout)
    assert.equal(await page.getByText('Ready', { exact: true }).count(), 0)
    const completeness = page.getByRole('region', { name: 'Cell completeness chart' }).locator('.js-plotly-plot')
    await completeness.locator('.main-svg').first().waitFor(timeout)
    assert.deepEqual(await completeness.evaluate((plot) => Array.from(plot.data[0].values)), [105, 3])
    const types = page.getByRole('region', { name: 'Column data types chart' }).locator('.js-plotly-plot')
    await types.locator('.main-svg').first().waitFor(timeout)
    assert.equal(await types.evaluate((plot) => Array.from(plot.data[0].x).reduce((sum, count) => sum + count, 0)), 9)
    const missing = page.getByRole('region', { name: 'Missing values chart' }).locator('.js-plotly-plot')
    await missing.locator('.main-svg').first().waitFor(timeout)
    assert.deepEqual(await missing.evaluate((plot) => Array.from(plot.data[0].customdata)), ['Sensor_Reading', 'Drought_Status'])
    await link('Data Preview').click()
    await page.getByText('Aster', { exact: true }).first().waitFor(timeout)
    await link('Column Analysis').click()
    await heading('Sample values').waitFor(timeout)
    await link('Data Quality').click()
    await heading('Missing values by column').waitFor(timeout)
    await link('Semantic Insights').click()
    await page.getByText('Rainfall_mm', { exact: true }).first().waitFor(timeout)
  })

  await step('cleaning previews require approval and save version history', async () => {
    await link('Visualizations').click()
    await button('Expand').click()
    await page.getByRole('dialog').locator('.main-svg').first().waitFor(timeout)
    await page.keyboard.press('Escape')
    await button('Customize').click()
    await page.getByRole('dialog').getByLabel('Title', { exact: true }).fill('Climate exploration')
    await button('Apply changes').click()
    await page.getByRole('heading',{name:'Climate exploration',exact:true}).locator('xpath=ancestor::section[1]').getByRole('button',{name:'Save chart',exact:true}).click()
    await page.getByRole('button', { name: /Open Climate exploration/ }).click()
    await page.getByText(/^Saved chart · .*Version 1$/).waitFor(timeout)
    const download = page.waitForEvent('download')
    await button('Export CSV').click()
    assert.equal((await download).suggestedFilename(),'chart-results.csv')
    await link('Cleaning').click()
    await page.getByRole('checkbox', { name: 'Select Median imputation for Sensor_Reading' }).check(timeout)
    await button('Preview changes').click()
    await page.getByRole('region', { name: 'Cleaning comparison' }).waitFor(timeout)
    await button('Reject preview').click()
    await page.getByText('Preview rejected.', { exact: true }).waitFor(timeout)
    await button('Preview changes').click()
    await button('Approve and apply').click()
    await page.getByText('Version 2 · Current', { exact: true }).waitFor(timeout)
    await link('Overview').click()
    await page.getByText('107 filled · 1 missing', { exact: true }).waitFor(timeout)
    await link('Visualizations').click()
    await page.getByText(/suggested views for version 2/).waitFor(timeout)
    await page.getByRole('button',{ name: /Open Climate exploration · v1/ }).click()
    await page.getByText(/^Saved chart · .*Version 1$/).waitFor(timeout)
  })

  await step('verified Plotly result, agent trace, follow-up and report export', async () => {
    await link('Ask your data').click()
    const question = page.getByRole('textbox', { name: 'Ask a question' })
    await question.fill('Show the top 2 countries by average rainfall')
    await button('Send question').click()
    const results = page.getByRole('region', { name: 'Numerical results' })
    await results.first().waitFor(timeout)
    await page.locator('.js-plotly-plot .main-svg').first().waitFor(timeout)
    await page.getByText('Critic Agent', { exact: true }).first().waitFor(timeout)
    assert.match(await page.locator('.validation-tag').first().innerText(), /Passed/)
    const rows = await results.first().locator('tbody tr').allInnerTexts()
    assert.deepEqual(rows.map((row) => row.trim().split(/\s+/).slice(0, 2)), [['Cedar', '80'], ['Boreal', '35']])
    await screenshot(page, 'analysis')
    await question.fill('Now compare their rainfall')
    await button('Send question').click()
    await results.nth(1).waitFor(timeout)
    assert.equal(await results.nth(1).locator('tbody tr').count(), 2)
    conversationUrl = page.url()
    assert.match(new URL(conversationUrl).searchParams.get('conversation'), /^\d+$/)
    await page.reload()
    await results.nth(1).waitFor(timeout)
    await link('Analysis history').click()
    await page.getByText('Now compare their rainfall', { exact: true }).first().click(timeout)
    await heading('Now compare their rainfall').waitFor(timeout)
    for (const extension of ['CSV', 'JSON']) {
      const [download] = await Promise.all([page.waitForEvent('download'), button('Download ' + extension).click()])
      assert.ok(download.suggestedFilename().endsWith('.' + extension.toLowerCase()))
    }
    await link('New analysis').click()
    await page.getByRole('combobox', { name: 'Chart', exact: true }).selectOption('bar')
    await question.fill('Draw a pie chart of countries')
    await button('Send question').click()
    await page.locator('.js-plotly-plot .pielayer .slice').first().waitFor(timeout)
    assert.equal(await page.locator('.js-plotly-plot .pielayer .slice').count(), 3)
    await question.fill('what are the columns name')
    await button('Send question').click()
    const columns = page.getByRole('region', { name: 'Dataset columns' })
    await columns.getByText('Rainfall_mm', { exact: true }).waitFor(timeout)
    assert.equal(await columns.locator('tbody tr').count(), 9)
    await page.getByRole('combobox', { name: 'Chart', exact: true }).selectOption('auto')
    await question.fill('How many records are in this dataset?')
    await button('Send question').click()
    const count = page.locator('.chat-turn').filter({ hasText: 'How many records are in this dataset?' }).last()
    await count.getByText(/^Counted \d+ records\.$/).waitFor(timeout)
    assert.equal(await count.locator('.chart-frame').count(), 0)
    await question.fill('Give me a complete statistical summary of the numerical columns.')
    await button('Send question').click()
    const summary = page.getByRole('region', { name: 'Numerical summary' })
    await summary.getByText('Rainfall_mm', { exact: true }).waitFor(timeout)
  })

  await step('dashboard live data, XLSX preview, errors, themes and mobile navigation', async () => {
    await link('Dashboard').click()
    await heading('Recent datasets').waitFor(timeout)
    await page.getByText('Give me a complete statistical summary of the numerical columns.', { exact: true }).waitFor(timeout)
    await screenshot(page, 'dashboard')
    await page.getByLabel('Dataset file').first().setInputFiles(fixture('sample.xlsx'))
    await page.waitForURL('**/datasets/*/overview', timeout)
    await link('Data Preview').click()
    await page.getByRole('region', { name: 'Dataset preview' }).waitFor(timeout)
    await page.goto(datasetUrl)
    const missing = new URL(page.url())
    missing.pathname = '/datasets/00000000-0000-4000-8000-000000000001/overview'
    await page.goto(missing.href)
    await page.getByRole('alert').getByText('Dataset not found.').waitFor(timeout)
    await button('Use light theme').click()
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light')
    await page.reload()
    await button('Use dark theme').waitFor(timeout)
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light')
    await button('Use dark theme').click()
    await page.setViewportSize({ width: 390, height: 844 })
    await button('Open navigation').click()
    await link('Dashboard').click()
    await heading('Dashboard').waitFor(timeout)
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark')
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })

  await step('logout, tenant isolation and login restoration', async () => {
    await button('Open navigation').click()
    await link('Settings').click()
    await button('Sign out').click()
    await heading('Sign in').waitFor(timeout)
    await page.goto(origin)
    await register(page, 'second-' + randomUUID() + '@example.test')
    await page.goto(datasetUrl)
    await page.getByRole('alert').getByText('Dataset not found.').waitFor(timeout)
    await button('Open navigation').click()
    await link('Settings').click()
    await button('Sign out').click()
    await page.goto(conversationUrl)
    await page.getByLabel('Email address').fill(email)
    await page.getByLabel('Password', { exact: true }).fill(password)
    await button('Sign in').click()
    await page.getByRole('region', { name: 'Numerical results' }).nth(1).waitFor(timeout)
    assert.deepEqual(browserErrors, [])
  })
})
