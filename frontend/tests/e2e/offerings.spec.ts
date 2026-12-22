/**
 * Phase 3 end to end: demo data loads, Home shows live counts and Readiness, "Who teaches what"
 * lists a class's courses, and the course editor opens with its live preview. Demo data is
 * removed again from Home.
 */
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, shot, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test.beforeEach(async ({ page, request }) => {
  await ensureSetup(request)
  await openApp(page)
})

test('demo data, readiness and who teaches what', async ({ page, request }) => {
  const terms = await (await request.get('/api/terms')).json()
  const load = await request.post('/api/demo/load', {
    data: { term_id: terms[0].id, scale: 'tiny' },
  })
  expect(load.ok()).toBeTruthy()

  await page.reload()
  await nav(page, 'Home')
  await expect(page.getByText('You are looking at demo data')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Readiness' })).toBeVisible()
  await shot(page, '07-home-readiness')

  await nav(page, 'Who teaches what')
  await expect(page.getByRole('heading', { name: 'Who teaches what' })).toBeVisible()
  await page.getByRole('table').getByRole('button').first().click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByText('This creates')).toBeVisible()
  await expect(drawer.getByText(/sessions? a week/)).toBeVisible()
  await shot(page, '08-offering-editor')
  await page.keyboard.press('Escape')

  await nav(page, 'Home')
  await page.getByRole('button', { name: 'Remove demo data' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Remove demo data' }).click()
  await expect(page.getByText('You are looking at demo data')).toBeHidden()
})
