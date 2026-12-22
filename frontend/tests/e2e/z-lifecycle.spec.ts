/**
 * Phase 7 end to end (runs last: it adds a term). Publish a timetable, restore it as a new
 * draft, change it, compare the two, open every report, find a free hall, then start the next
 * term as a copy, confirm what was copied, and archive the old term.
 */
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, shot, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test.beforeEach(async ({ page, request }) => {
  await ensureSetup(request)
  await openApp(page)
})

test('publish, compare, reports, free hall, clone a term, archive', async ({ page, request }) => {
  const terms = await (await request.get('/api/terms')).json()
  const term = terms[0].id
  if (!(await (await request.get('/api/demo')).json()).has_demo)
    await request.post('/api/demo/load', { data: { term_id: term, scale: 'tiny' } })
  const release = await (
    await request.post(`/api/terms/${term}/versions`, { data: { name: 'Release 1' } })
  ).json()
  const draft = release.id
  const sessions = await (await request.get(`/api/terms/${term}/sessions`)).json()
  const halls = await (await request.get('/api/halls')).json()
  const place = (vid: number, i: number, day: number, start: number) =>
    request.patch(`/api/versions/${vid}/placements`, {
      data: {
        ops: [{ session_id: sessions[i].id, day, start_period: start, hall_id: halls[0].id }],
      },
    })
  await place(draft, 0, 0, 1)
  await place(draft, 1, 1, 3)

  // publish from the timetable
  await page.reload()
  await nav(page, 'Timetable')
  await expect(page.locator('[data-grid]')).toBeVisible()
  await page.getByRole('combobox', { name: 'Timetable version' }).click()
  await page.getByRole('option', { name: 'Release 1' }).click()
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Publish' }).click()
  await expect(page.getByText('Published', { exact: true }).first()).toBeVisible()

  // restore it as a new draft and move one session
  await page.getByRole('button', { name: /Timetable version: more/ }).click()
  await page.getByRole('menuitem', { name: 'Restore as new draft' }).click()
  await expect(page.getByText('(copy)').first()).toBeVisible()
  const versions = await (await request.get(`/api/terms/${term}/versions`)).json()
  const copyId = versions.find((v: { based_on: number | null }) => v.based_on === draft).id
  await place(copyId, 0, 3, 5)

  // compare the two timetables
  await page.reload()
  await page.getByRole('button', { name: /Timetable version: more/ }).click()
  await page.getByRole('menuitem', { name: 'Compare…' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('1 moved, 0 added, 0 removed')).toBeVisible()
  await shot(page, '18-compare')
  await expect(dialog.getByRole('button', { name: 'Notice (PDF)' })).toBeVisible()
  await page.keyboard.press('Escape')

  // reports
  await nav(page, 'Reports')
  await expect(page.getByRole('tab', { name: 'Teacher workload' })).toBeVisible()
  for (const tab of ['Hall use', 'Class days', 'Preferences', 'What changed']) {
    await page.getByRole('tab', { name: tab }).click()
    await expect(page.getByRole('tabpanel')).toBeVisible()
  }
  await page.getByRole('tab', { name: 'Hall use' }).click()
  await expect(page.getByRole('group', { name: 'Hall use by day and period' })).toBeVisible()
  await shot(page, '19-reports')

  // free hall finder
  await nav(page, 'Halls')
  await page.getByRole('button', { name: 'Find a free hall' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Look' }).click()
  await expect(page.getByRole('dialog').getByRole('status')).toContainText(/free|No hall/)
  await page.keyboard.press('Escape')

  // next term as a copy
  await nav(page, 'Settings')
  await page.getByRole('link', { name: /Term/ }).first().click()
  await page.getByRole('button', { name: 'New term' }).click()
  const nt = page.getByRole('dialog')
  await expect(nt.getByRole('heading', { name: 'Start a new term' })).toBeVisible()
  await shot(page, '20-new-term')
  await nt.getByRole('button', { name: 'Create term' }).click()
  await expect(page.getByRole('heading', { name: 'Check what was copied' })).toBeVisible()
  await shot(page, '21-review')
  await page.getByRole('button', { name: 'Confirm all' }).click()
  await expect(page.getByRole('heading', { name: 'Check what was copied' })).toBeHidden()

  // archive the original term: it turns read-only
  await nav(page, 'Settings')
  await page.getByRole('link', { name: /Term/ }).first().click()
  const row = page
    .getByRole('listitem')
    .filter({ has: page.getByRole('button', { name: 'July-December 2026', exact: true }) })
  await row.getByRole('button', { name: 'Archive' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Archive' }).click()
  await expect(row.getByText('Archived', { exact: true })).toBeVisible()
  await row.getByRole('button', { name: 'July-December 2026' }).click()
  await expect(page.getByText('This term is archived')).toBeVisible()
  await shot(page, '22-archived')
})

test('about, help, shortcuts and diagnostics', async ({ page }) => {
  await nav(page, 'Settings')
  await page.getByRole('link', { name: 'About' }).click()
  await expect(page.getByRole('link', { name: 'Download diagnostics' })).toBeVisible()

  await nav(page, 'Help')
  await expect(page.getByRole('heading', { name: 'Help', level: 1 })).toBeVisible()
  await page.keyboard.press('?')
  await expect(page.getByRole('dialog').getByText('Show these shortcuts')).toBeVisible()
  await shot(page, '24-shortcuts')
  await page.keyboard.press('Escape')
})
