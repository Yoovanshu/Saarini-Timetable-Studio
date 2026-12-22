/** Shared e2e helpers: make sure a term exists and setup is complete, open the app, screenshot + axe. */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, type APIRequestContext, type Page } from '@playwright/test'

const SHOTS = 'e2e-screens'

export async function ensureSetup(request: APIRequestContext) {
  const status = await (await request.get('/api/setup/status')).json()
  if (status.setup_completed) return
  const terms = await (await request.get('/api/terms')).json()
  if (!terms.length) {
    await request.post('/api/terms', {
      data: {
        name: 'July-December 2026',
        parity: 'odd',
        start_month: 7,
        start_year: 2026,
        end_month: 12,
        end_year: 2026,
      },
    })
  }
  await request.post('/api/setup/complete')
}

export async function openApp(page: Page) {
  await page.goto('/')
  // "What's new" shows once after an update; dismiss it like a user would
  const home = page.getByRole('link', { name: 'Home' })
  const gotIt = page.getByRole('button', { name: 'Got it' })
  await expect(home.or(gotIt)).toBeVisible()
  // the box opens a moment after Home appears, and only when this version has notes
  await gotIt.click({ timeout: 1500 }).catch(() => {})
  await expect(home).toBeVisible()
}

export async function shot(page: Page, name: string) {
  await page.waitForTimeout(250) // let colour transitions finish
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
  const bad = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
  expect(
    bad.map(
      (v) => `${name}: ${v.id} ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(', ')})`,
    ),
  ).toEqual([])
}

/** Click a page in the left sidebar (avoids matching links elsewhere on the page). */
export async function nav(page: Page, name: string) {
  await page
    .getByRole('navigation', { name: 'Main' })
    .getByRole('link', { name, exact: true })
    .click()
}
