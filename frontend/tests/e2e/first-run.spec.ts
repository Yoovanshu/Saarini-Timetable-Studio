/**
 * First run end to end: wizard (welcome, institution, term, time grid, halls) -> Home ->
 * settings. Saves screenshots for the design review in test-results/screens.
 */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

const SHOTS = 'e2e-screens'
async function shot(page: Page, name: string) {
  await page.waitForTimeout(250) // let colour transitions finish
  // slow machines: wait until fades and slides (e.g. a toast appearing) have really ended
  await page.evaluate(`Promise.race([
    Promise.all(document.getAnimations().map((a) => a.finished.catch(() => 0))),
    new Promise((resolve) => setTimeout(resolve, 3000)),
  ])`)
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
  // Accessibility: no serious or critical axe violations on any screen we capture
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
  const bad = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
  expect(
    bad.map(
      (v) => `${name}: ${v.id} ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(', ')})`,
    ),
  ).toEqual([])
}

test.describe.configure({ mode: 'serial' })

test('first run wizard, home and settings', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Welcome to Saarini' })).toBeVisible()
  await shot(page, '01-welcome')

  await page.getByRole('button', { name: 'Continue' }).click()

  await expect(page.getByRole('heading', { name: 'Your institution' })).toBeVisible()
  await page.getByLabel('Department name').fill('Department of Demo Studies')
  await shot(page, '02-institution')
  await page.getByRole('button', { name: 'Save and continue' }).click()

  await expect(page.getByRole('heading', { name: 'Your first term' })).toBeVisible()
  await expect(page.getByLabel('Term name')).not.toHaveValue('')
  await expect(page.getByRole('group', { name: 'Half-year' })).toBeVisible()
  await expect(
    page.getByRole('button', { pressed: true, name: /^(July-December|January-June):/ }),
  ).toHaveCount(1)
  await shot(page, '03-term')
  await page.getByRole('button', { name: 'Save and continue' }).click()

  await expect(page.getByRole('heading', { name: 'The daily time grid' })).toBeVisible()
  await expect(page.getByLabel('Starts 1', { exact: true })).toHaveValue('08:25')
  await shot(page, '04-time-grid')
  await page.getByRole('button', { name: 'Save and continue' }).click()

  await expect(page.getByRole('heading', { name: 'Your halls' })).toBeVisible()
  await page.getByLabel('How many halls?').fill('3')
  await page.getByRole('button', { name: 'Make rows' }).click()
  for (const [i, seats] of [
    ['1', '40'],
    ['2', '80'],
    ['3', '150'],
  ] as const) {
    await page.getByLabel(`Seats ${i}`, { exact: true }).fill(seats)
  }
  await shot(page, '05-halls')
  await page.getByRole('button', { name: 'Save and continue' }).click()

  await expect(page.getByRole('heading', { name: 'How would you like to start?' })).toBeVisible()
  await shot(page, '05b-start')
  await page.getByRole('button', { name: /Add things manually/ }).click()
  await expect(page.getByRole('heading', { name: 'Saarini is ready' })).toBeVisible()
  await page.getByRole('button', { name: 'Go to Home' }).click()
  // "What's new" shows once after an update, but only when this version has notes: dismiss it if it appears
  const home = page.getByRole('link', { name: 'Home' })
  const gotIt = page.getByRole('button', { name: 'Got it' })
  await expect(home.or(gotIt)).toBeVisible()
  await gotIt.click({ timeout: 1500 }).catch(() => {}) // opens a moment after Home appears
  await page.getByRole('link', { name: 'Home' }).click()

  await expect(page.getByRole('heading', { name: 'Hello' })).toBeVisible()
  await expect(page.getByText('3 halls')).toBeVisible()
  await shot(page, '06-home')

  await page.getByRole('link', { name: 'Settings' }).click()
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  await shot(page, '07-settings-institution')
  await page.getByRole('link', { name: 'Time grid' }).click()
  await expect(page.getByText('How a day looks')).toBeVisible()
  await shot(page, '08-settings-time-grid')
  await page.getByRole('link', { name: 'Lists' }).click()
  await expect(page.getByLabel('Name 1', { exact: true })).toHaveValue('Small')
  await shot(page, '09-settings-lists')
  await page.getByRole('link', { name: 'Backups and data' }).click()
  await page.getByRole('button', { name: 'Back up now' }).click()
  await expect(page.getByText('Made by hand')).toBeVisible()
  await shot(page, '11-settings-backups')
  await page.getByRole('link', { name: 'Audit log' }).click()
  await expect(page.getByText('Backed up').first()).toBeVisible()
  await shot(page, '12-settings-audit')

  await page.getByRole('button', { name: /Search or jump to/ }).click()
  await expect(page.getByPlaceholder('Type a page or action…')).toBeVisible()
  await shot(page, '13-command-palette')
  await page.keyboard.press('Escape')

  await page.getByRole('link', { name: 'Home' }).click()
  await expect(page.getByRole('heading', { name: 'Hello' })).toBeVisible()
})
