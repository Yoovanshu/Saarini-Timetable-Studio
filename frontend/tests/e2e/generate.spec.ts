/**
 * Phase 5 end to end: add a rule from a preset and set an importance on the Rules screen,
 * then generate from Home, stop early and keep the best, and open the result.
 */
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, shot, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test.beforeEach(async ({ page, request }) => {
  await ensureSetup(request)
  await openApp(page)
})

test('rules screen: preset rule and importance', async ({ page, request }) => {
  const terms = await (await request.get('/api/terms')).json()
  const status = await (await request.get('/api/demo')).json()
  if (!status.has_demo)
    await request.post('/api/demo/load', { data: { term_id: terms[0].id, scale: 'tiny' } })
  await page.reload()
  await nav(page, 'Rules & preferences')
  await page.getByRole('button', { name: 'Keep Wednesday P9-P10 free for everyone' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Add a rule' })).toBeVisible()
  await shot(page, '12-rule-editor')
  await dialog.getByRole('button', { name: 'Save rule' }).click()
  await expect(page.getByText('Everyone must be free on Wednesday, P9-P10.')).toBeVisible()
  await page
    .getByRole('radiogroup', { name: 'Teacher preferences' })
    .getByRole('radio', { name: 'Very high' })
    .click()
  await expect(
    page
      .getByRole('radiogroup', { name: 'Teacher preferences' })
      .getByRole('radio', { name: 'Very high' }),
  ).toHaveAttribute('aria-checked', 'true')
  await shot(page, '13-rules')
})

test('generate from Home, stop and keep best, open the result', async ({ page }) => {
  test.setTimeout(120_000)
  await nav(page, 'Home')
  await page.getByRole('button', { name: 'Generate timetable' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Next' }).click()
  await shot(page, '14-generate-options')
  await dialog.getByRole('button', { name: 'Generate' }).click()
  // Small data may be solved (and proven best) before progress shows; stop it if still running.
  const stop = dialog.getByRole('button', { name: 'Stop and keep best' })
  const open = dialog.getByRole('button', { name: 'Open timetable' })
  await expect(stop.or(open)).toBeVisible({ timeout: 20_000 })
  if (await stop.isVisible()) {
    await shot(page, '15-generate-progress')
    await stop.click({ timeout: 3_000 }).catch(() => {}) // it may finish on its own meanwhile
  }
  await expect(dialog.getByRole('button', { name: 'Open timetable' })).toBeVisible({
    timeout: 30_000,
  })
  await expect(dialog.getByText(/sessions placed\./)).toBeVisible()
  await expect(dialog.getByText('0 clashes.')).toBeVisible()
  await shot(page, '16-generate-done')
  await dialog.getByRole('button', { name: 'Open timetable' }).click()
  await expect(page.locator('[data-grid]')).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: 'placed' })).toContainText(
    /\b[1-9]\d* placed/,
  )
})
