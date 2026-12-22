/**
 * Captures the screenshots of the guide into docs/screens/. Not part of the normal
 * run: `GUIDE=1 npm run e2e -- guide-screens` (it walks the real screens on made-up data).
 */
import { mkdirSync } from 'node:fs'
import path from 'node:path'

import { expect, type Page, test } from '@playwright/test'

const OUT = path.resolve(process.cwd(), '../docs/screens')
test.skip(!process.env.GUIDE, 'Only runs when GUIDE=1')
test.describe.configure({ mode: 'serial' })

async function snap(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true })
  await page.waitForTimeout(400)
  await page.screenshot({ path: path.join(OUT, `${name}.png`) })
}

test('walk the app and take the guide screenshots', async ({ page, request }) => {
  test.setTimeout(240_000)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Welcome to Saarini' })).toBeVisible()
  await snap(page, '01-first-start')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel('Department name').fill('Department of Demo Studies')
  await snap(page, '02-institution')
  await page.getByRole('button', { name: 'Save and continue' }).click()
  await snap(page, '03-term')
  await page.getByRole('button', { name: 'Save and continue' }).click()
  await snap(page, '04-time-grid')
  await page.getByRole('button', { name: 'Save and continue' }).click()
  await page.getByLabel('How many halls?').fill('3')
  await page.getByRole('button', { name: 'Make rows' }).click()
  for (const [i, seats] of [
    ['1', '40'],
    ['2', '80'],
    ['3', '150'],
  ] as const)
    await page.getByLabel(`Seats ${i}`, { exact: true }).fill(seats)
  await snap(page, '05-halls')
  await page.getByRole('button', { name: 'Save and continue' }).click()
  await snap(page, '06-start-choice')
  await page.getByRole('button', { name: /Explore with demo data/ }).click()
  await page.getByRole('button', { name: 'Go to Home' }).click()
  // "What's new" shows once after an update, but only when this version has notes: dismiss it if it appears
  const home = page.getByRole('link', { name: 'Home' })
  const gotIt = page.getByRole('button', { name: 'Got it' })
  await expect(home.or(gotIt)).toBeVisible()
  await gotIt.click({ timeout: 1500 }).catch(() => {}) // the box opens a moment after Home appears

  // make a populated timetable through the API (the same thing the Generate button does)
  const term = (await (await request.get('/api/terms')).json())[0].id
  const version = (
    await (await request.post(`/api/terms/${term}/versions`, { data: { name: 'Draft 1' } })).json()
  ).id
  const job = await (
    await request.post('/api/solver/jobs', {
      data: { version_id: version, budget_seconds: 8, target: 'current' },
    })
  ).json()
  for (let i = 0; i < 60; i++) {
    const s = await (await request.get(`/api/solver/jobs/${job.id}`)).json()
    if (['done', 'stopped', 'failed'].includes(s.status)) break
    await new Promise((r) => setTimeout(r, 500))
  }

  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Hello/ })).toBeVisible()
  await snap(page, '07-home')
  const go = async (name: string, shot: string) => {
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name }).click()
    await page.waitForLoadState('networkidle')
    await snap(page, shot)
  }
  await go('Teachers', '08-teachers')
  await go('Courses', '09-courses')
  await go('Classes & students', '10-classes')
  await go('Who teaches what', '11-who-teaches-what')
  await page.getByRole('table').getByRole('button').first().click()
  await snap(page, '12-course-editor')
  await page.keyboard.press('Escape')
  // "Add subjects for a class": a ticked subject, a suggested one and a new course row
  const demoClasses = await (await request.get(`/api/terms/${term}/cohorts`)).json()
  const ib = demoClasses.find((c: { display_name: string }) => c.display_name === 'DMBA-IB Sem I')
  const demoCourse = await request.post('/api/courses', {
    data: {
      code: 'DC IB1.9',
      name: 'Demo Course 1.20',
      type: 'core',
      default_lecture_periods: 3,
      default_tutorial_periods: 0,
      default_practical_periods: 0,
      programme_hints: [{ programme_id: ib.programme_id, semester: ib.semester }],
    },
  })
  await page.setViewportSize({ width: 1366, height: 1280 }) // tall enough to show every row
  await page.getByRole('button', { name: 'Add subjects for a class' }).click()
  const subjects = page.getByRole('dialog')
  await expect(subjects.getByRole('table', { name: 'Subjects of the class' })).toBeVisible()
  await subjects.getByRole('button', { name: 'New course' }).click()
  await subjects.getByLabel('Course name').fill('Demo Course Lab')
  await subjects.getByLabel('Code', { exact: true }).fill('DC 9.1')
  await subjects.getByLabel('Tutorial periods a week for Demo Course Lab').fill('1')
  await subjects.getByLabel('Practical periods a week for Demo Course Lab').fill('1')
  await subjects.getByRole('button', { name: 'Check' }).click()
  await page.waitForLoadState('networkidle')
  await subjects.getByRole('table', { name: 'Subjects of the class' }).scrollIntoViewIfNeeded()
  await subjects
    .locator('div.overflow-y-auto')
    .first()
    .evaluate((el) => el.scrollTo(0, 0))
  await snap(page, '27-subjects-for-a-class')
  await page.keyboard.press('Escape')
  await request.delete(`/api/courses/${(await demoCourse.json()).id}`) // leave no course behind
  await page.setViewportSize({ width: 1366, height: 768 })
  await go('Rules & preferences', '13-rules')
  await go('Timetable', '14-timetable')
  await page.getByRole('button', { name: 'Class', exact: true }).click()
  await snap(page, '15-timetable-class')
  await page.getByRole('button', { name: 'Export', exact: true }).click()
  await snap(page, '16-export')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Generate', exact: true }).click()
  await snap(page, '17-generate')
  await page.keyboard.press('Escape')
  await go('Reports', '18-reports')
  await go('Import / Export', '19-import-export')
  await go('Halls', '20-halls')
  await go('Settings', '21-settings')
  for (const [label, shot] of [
    ['Term and teaching days', '22-terms'],
    ['Backups and data', '23-backups'],
  ] as const) {
    await page.getByRole('link', { name: label }).click()
    await page.waitForLoadState('networkidle')
    await snap(page, shot)
  }
  await go('Help', '26-help')
})
