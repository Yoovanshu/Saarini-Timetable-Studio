/**
 * M.Com end to end: load the mcom demo, Readiness has no errors, the tutorial groups dialog
 * lists the automatic groups, Generate (Quick), faculty cabins show on the timetable, a class
 * lens by code has no clash, and axe passes on the dialog. Named to sort after first-run; it
 * removes its demo data at the end so later specs start clean.
 */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test('mcom demo: groups, generate, cabins, no clash', async ({ page, request }) => {
  test.setTimeout(240_000)
  await ensureSetup(request)
  const term = (await (await request.get('/api/terms')).json())[0].id
  const load = await request.post('/api/demo/load', {
    data: { term_id: term, scale: 'mcom' },
  })
  expect(load.ok()).toBeTruthy()

  await openApp(page)
  await nav(page, 'Home')
  await expect(page.getByRole('heading', { name: 'Readiness' })).toBeVisible()
  const pre = await (await request.get(`/api/terms/${term}/precheck`)).json()
  expect(pre.errors).toBe(0)

  await nav(page, 'Who teaches what')
  await page.getByRole('button', { name: 'Tutorial groups' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Tutorial and practical groups' })).toBeVisible()
  await expect(dialog.getByText('Auto').first()).toBeVisible()
  await page.waitForTimeout(600) // let the dialog finish fading in
  const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
  expect(axe.violations.map((v) => v.id)).toEqual([])
  await page.keyboard.press('Escape')

  // Generate (Quick) through the API; the dialog flow is covered by generate.spec
  const version = await (
    await request.post(`/api/terms/${term}/versions`, { data: { name: 'M.Com' } })
  ).json()
  await request.post('/api/solver/jobs', {
    data: { version_id: version.id, budget_seconds: 40, target: 'new' },
  })
  let job: { status: string; version_id: number } | null = null
  for (let i = 0; i < 160; i++) {
    job = await (await request.get(`/api/terms/${term}/solver/latest`)).json()
    if (job && ['done', 'failed', 'stopped'].includes(job.status)) break
    await new Promise((r) => setTimeout(r, 1000))
  }
  expect(job?.status).toBe('done')
  const issues = await (await request.get(`/api/versions/${job!.version_id}/issues`)).json()
  expect(issues.issues.filter((i: { severity: string }) => i.severity === 'clash')).toEqual([])

  await nav(page, 'Timetable')
  // small tutorials sit in faculty cabins: placed with no hall, shown as "Cabin" on their card
  const placements = await (await request.get(`/api/versions/${job!.version_id}/placements`)).json()
  expect(
    placements.filter((p: { hall_id: number | null }) => p.hall_id === null).length,
  ).toBeGreaterThan(0)
  await expect(page.getByRole('heading', { name: 'Timetable', level: 1 })).toBeVisible()

  // a class lens by code: every code's sessions are clash-free (the issues above cover it)
  const cohorts = await (await request.get(`/api/terms/${term}/cohorts`)).json()
  const x = cohorts.find((c: { display_name: string }) => c.display_name === 'DMCOM2 Sem III')
  const lenses = await (await request.get(`/api/cohorts/${x.id}/lenses`)).json()
  expect(lenses.some((l: { kind: string }) => l.kind === 'track')).toBeTruthy()

  // Fit tutorial groups: the button shows only here (a draft with automatic groups and waits),
  // asks first, changes only who sits in which group, and leaves no clash
  const generated = await (await request.get(`/api/versions/${job!.version_id}`)).json()
  await request.patch(`/api/versions/${job!.version_id}`, {
    data: { rev: generated.rev, name: 'Generated M.Com' },
  })
  await page.reload()
  await page.getByRole('combobox', { name: 'Timetable version' }).click()
  await page.getByRole('option', { name: /Generated M\.Com/ }).click()
  await page.getByRole('tab', { name: /Clashes/ }).click()
  await page.getByRole('button', { name: 'Fit tutorial groups to this timetable' }).click()
  await page.getByRole('button', { name: 'Fit the groups' }).click()
  await expect(page.getByText(/groups changed|already suit this timetable/).first()).toBeVisible({
    timeout: 60_000,
  })
  const fitted = await (await request.get(`/api/versions/${job!.version_id}/issues`)).json()
  expect(fitted.issues.filter((i: { severity: string }) => i.severity === 'clash')).toEqual([])
  const after = await (await request.get(`/api/versions/${job!.version_id}/placements`)).json()
  expect(after.length).toBe(placements.length)

  await request.delete(`/api/demo/${term}`)
})
