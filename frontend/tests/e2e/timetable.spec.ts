/**
 * Phase 4 end to end: make a draft, place a session from the tray by dragging, see the
 * status update, undo with the keyboard, switch views, and check every view with axe.
 */
import { expect, type Page, test } from '@playwright/test'

import { ensureSetup, nav, shot, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test.beforeEach(async ({ page, request }) => {
  await ensureSetup(request)
  await openApp(page)
})

async function drag(page: Page, from: string, toX: number, toY: number) {
  const box = await page.locator(from).first().boundingBox()
  if (!box) throw new Error(`no box for ${from}`)
  await page.mouse.move(box.x + 20, box.y + 10)
  await page.mouse.down()
  await page.mouse.move(box.x + 40, box.y + 20, { steps: 4 })
  await page.mouse.move(toX, toY, { steps: 12 })
  await page.waitForTimeout(300)
  await page.mouse.up()
}

test('timetable workspace: place, undo, views', async ({ page, request }) => {
  const terms = await (await request.get('/api/terms')).json()
  const status = await (await request.get('/api/demo')).json()
  if (!status.has_demo)
    await request.post('/api/demo/load', { data: { term_id: terms[0].id, scale: 'tiny' } })

  await page.reload()
  await nav(page, 'Timetable')
  const create = page.getByRole('button', { name: 'Make a draft timetable' })
  await expect(page.locator('[data-grid]').or(create)).toBeVisible()
  if (await create.isVisible()) await create.click()
  await expect(page.locator('[data-grid]')).toBeVisible()
  const statusBar = page.getByRole('status').filter({ hasText: 'placed' })
  await expect(statusBar).toContainText('0 placed')
  await shot(page, '09-timetable-empty')

  // drag the first unplaced card onto the first hall row, first period
  const cell = page.locator('[data-grid] [role="group"][aria-label]').first()
  const cbox = await cell.boundingBox()
  if (!cbox) throw new Error('no hall row')
  await drag(page, 'aside[aria-label="Unplaced"] [data-session]', cbox.x + 176 + 40, cbox.y + 20)
  const anyway = page.getByRole('button', { name: 'Place anyway' })
  if (await anyway.isVisible().catch(() => false)) await anyway.click()
  await expect(statusBar).toContainText('1 placed')
  await shot(page, '10-timetable-placed')

  // keyboard undo
  await page.locator('main').click({ position: { x: 5, y: 5 } })
  await page.keyboard.press('ControlOrMeta+z')
  await expect(statusBar).toContainText('0 placed')

  // auto-place from the tray, then select and inspect it
  await page.getByRole('button', { name: 'Auto-place' }).last().click()
  await expect(statusBar).toContainText('1 placed')
  await page.getByRole('tab', { name: 'Details' }).click()

  for (const view of ['Hall', 'Class', 'Teacher', 'Overview']) {
    await page
      .getByRole('group', { name: 'Day' })
      .first()
      .getByRole('button', { name: view })
      .click()
    await expect(page.locator('[data-grid]')).toBeVisible()
    await shot(page, `11-timetable-${view.toLowerCase()}`)
  }
  await page.getByRole('tab', { name: /Clashes/ }).click()
  await expect(page.getByText('Not placed', { exact: false }).first()).toBeVisible()
})
