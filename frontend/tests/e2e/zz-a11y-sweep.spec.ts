/**
 * Accessibility sweep (Phase 9): every screen, first with no data (empty states) and then with
 * demo data and a timetable, checked with axe (WCAG 2.1 A and AA). Runs last: it adds demo data.
 */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, type Page, test } from '@playwright/test'

import { ensureSetup, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

const ROUTES = [
  '/',
  '/timetable',
  '/offerings',
  '/classes',
  '/teachers',
  '/halls',
  '/courses',
  '/rules',
  '/import-export',
  '/reports',
  '/help',
  '/settings/institution',
  '/settings/term',
  '/settings/time-grid',
  '/settings/lists',
  '/settings/appearance',
  '/settings/backups',
  '/settings/audit',
  '/settings/about',
]

async function sweep(page: Page, label: string) {
  const problems: string[] = []
  for (const route of ROUTES) {
    await page.goto(route)
    await page.waitForLoadState('networkidle')
    await expect(page.locator('#main'), route).toBeVisible()
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze()
    for (const v of results.violations)
      problems.push(
        `${label} ${route}: ${v.id} (${v.impact}) ${v.help} -> ${v.nodes
          .slice(0, 2)
          .map((n) => n.target.join(' '))
          .join(', ')}`,
      )
  }
  expect(problems).toEqual([])
}

test.beforeEach(async ({ request }) => {
  await ensureSetup(request)
})

test('every screen is axe-clean with no data (empty states)', async ({ page }) => {
  test.setTimeout(180_000)
  await openApp(page)
  await sweep(page, 'empty')
})

test('every screen is axe-clean with demo data and a timetable', async ({ page, request }) => {
  test.setTimeout(240_000)
  const term = (await (await request.get('/api/terms')).json())[0].id
  if (!(await (await request.get('/api/demo')).json()).has_demo)
    await request.post('/api/demo/load', { data: { term_id: term, scale: 'small' } })
  const version = await (
    await request.post(`/api/terms/${term}/versions`, { data: { name: 'Sweep' } })
  ).json()
  await request.post('/api/solver/jobs', {
    data: { version_id: version.id, budget_seconds: 5, target: 'current' },
  })
  for (let i = 0; i < 40; i++) {
    const s = await (await request.get(`/api/terms/${term}/solver/latest`)).json()
    if (s && ['done', 'failed', 'stopped'].includes(s.status)) break
    await new Promise((r) => setTimeout(r, 500))
  }
  await openApp(page)
  await sweep(page, 'populated')
  // the tutorial groups dialog
  await page.goto('/offerings')
  await page.getByRole('button', { name: 'Tutorial groups' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(600) // let the dialog finish fading in
  const dlg = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
  expect(
    dlg.violations.map(
      (v) => `groups dialog: ${v.id} ${v.nodes.map((n) => n.html.slice(0, 160)).join(' | ')}`,
    ),
  ).toEqual([])
  await page.keyboard.press('Escape')
  // and the timetable's other views
  await page.goto('/timetable')
  for (const view of ['Hall', 'Class', 'Teacher', 'Overview']) {
    await page
      .getByRole('group', { name: 'Day' })
      .first()
      .getByRole('button', { name: view })
      .click()
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
    expect(results.violations.map((v) => `${view}: ${v.id}`)).toEqual([])
  }
})
