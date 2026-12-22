/**
 * Phase 6 end to end: generate a small timetable, open Export, download a PDF and an Excel
 * file from the real dialog, and check the files are what they claim to be.
 */
import { readFileSync } from 'node:fs'

import { expect, test } from '@playwright/test'

import { ensureSetup, nav, shot, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test.beforeEach(async ({ page, request }) => {
  await ensureSetup(request)
  await openApp(page)
})

test('export a PDF and an Excel file from the timetable', async ({ page, request }) => {
  const terms = await (await request.get('/api/terms')).json()
  if (!(await (await request.get('/api/demo')).json()).has_demo)
    await request.post('/api/demo/load', { data: { term_id: terms[0].id, scale: 'tiny' } })
  await page.reload()
  await nav(page, 'Timetable')
  const grid = page.locator('[data-grid]')
  const create = page.getByRole('button', { name: 'Make a draft timetable' })
  await expect(grid.or(create)).toBeVisible()
  if (await create.isVisible()) await create.click()
  await expect(grid).toBeVisible()
  // fill the draft so there is something to print
  for (let i = 0; i < 4; i++) {
    const auto = page.getByRole('button', { name: 'Auto-place' })
    if ((await auto.count()) === 0) break
    await auto.last().click()
    await page.waitForTimeout(500)
  }

  await page.getByRole('button', { name: 'Export', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Export timetable' })).toBeVisible()
  await expect(dialog.getByText('This is a draft. Every page is marked DRAFT.')).toBeVisible()
  await shot(page, '17-export-dialog')

  const [pdf] = await Promise.all([
    page.waitForEvent('download'),
    dialog.getByRole('button', { name: 'Export', exact: true }).click(),
  ])
  expect(pdf.suggestedFilename()).toMatch(/^timetable-.*-draft\.pdf$/)
  const pdfBytes = readFileSync(await pdf.path())
  expect(pdfBytes.subarray(0, 5).toString()).toBe('%PDF-')

  await page.getByRole('button', { name: 'Export', exact: true }).click()
  await dialog.getByLabel('Excel', { exact: true }).click()
  await dialog.getByLabel('List of all sessions (Excel only)').check()
  const [xlsx] = await Promise.all([
    page.waitForEvent('download'),
    dialog.getByRole('button', { name: 'Export', exact: true }).click(),
  ])
  expect(xlsx.suggestedFilename()).toMatch(/\.xlsx$/)
  expect(
    readFileSync(await xlsx.path())
      .subarray(0, 2)
      .toString(),
  ).toBe('PK') // a zip package

  // leave the draft empty again for the other specs
  const versions = await (await request.get(`/api/terms/${terms[0].id}/versions`)).json()
  for (const v of versions) {
    const rows = await (await request.get(`/api/versions/${v.id}/placements`)).json()
    if (rows.length)
      await request.patch(`/api/versions/${v.id}/placements`, {
        data: {
          ops: rows.map((r: { session_id: number }) => ({
            session_id: r.session_id,
            unplace: true,
          })),
        },
      })
  }
})
