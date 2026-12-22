/**
 * Subjects for a class end to end, on made-up data: an MBA-like class with two sections and no
 * student codes. "Add subjects for a class" adds a course with 3 lecture and 1 practical periods
 * (it appears in the list with Group A and Group B), then a brand-new course with a tutorial and
 * a practical. The dialog passes axe. A subject that is already set up can only change its
 * periods: "Who attends" is text, and a period change sends one row and reports "1 changed".
 * Everything it makes is removed at the end, also after a failure, so later specs start clean.
 * Named to sort after first-run.
 */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test('subjects for a class: add a course, add a new course, Group A and Group B', async ({
  page,
  request,
}) => {
  await ensureSetup(request)
  const term = (await (await request.get('/api/terms')).json())[0].id
  const made: { prog?: number; cohort?: number; course?: number } = {}
  try {
    const prog = await (
      await request.post('/api/programmes', {
        data: { name: 'Demo Plain', code: 'DPL' },
      })
    ).json()
    made.prog = prog.id
    const cohort = await (
      await request.post(`/api/terms/${term}/cohorts`, {
        data: {
          programme_id: prog.id,
          semester: 3,
          sections: [
            { name: 'A', strength: 60 },
            { name: 'B', strength: 40 },
          ],
        },
      })
    ).json()
    made.cohort = cohort.id
    const madeCourse = await request.post('/api/courses', {
      data: {
        code: 'MB 3.1',
        name: 'Demo Course MB 3.1',
        default_lecture_periods: 3,
        default_tutorial_periods: 0,
        default_practical_periods: 0,
      },
    })
    expect(madeCourse.ok()).toBeTruthy()
    made.course = (await madeCourse.json()).id

    await openApp(page)
    await nav(page, 'Who teaches what')
    await page.getByRole('button', { name: DPL_CLASS() }).click()

    // 1. add a course from the list: 3 lecture + 1 practical
    await page.getByRole('button', { name: 'Add subjects for a class' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('heading', { name: 'Subjects for a class' })).toBeVisible()
    await expect(dialog.getByRole('table', { name: 'Subjects of the class' })).toBeVisible()
    // an MBA-like class shows no track choices
    await dialog.getByRole('combobox', { name: 'Course from the list' }).click()
    await page.getByRole('option', { name: /Demo Course MB 3\.1/ }).click()
    const practical = dialog.getByLabel('Practical periods a week for Demo Course MB 3.1')
    await practical.fill('1')
    await expect(dialog.getByLabel('Lecture periods a week for Demo Course MB 3.1')).toHaveValue(
      '3',
    )
    await dialog.getByRole('combobox', { name: 'Who attends Demo Course MB 3.1' }).click()
    await expect(page.getByRole('option', { name: 'Everyone in the class' })).toBeVisible()
    await expect(page.getByRole('option', { name: /track/i })).toHaveCount(0)
    await page.keyboard.press('Escape')
    await dialog.getByRole('button', { name: 'Check' }).click()
    await expect(dialog.getByText('1 to add')).toBeVisible()
    await expect(dialog).toHaveAttribute('data-state', 'open') // fully open before axe looks
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
    expect(
      axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`),
    ).toEqual([])
    await dialog.getByRole('button', { name: 'Save subjects' }).click()
    await expect(dialog).toBeHidden()
    const row = page.getByRole('row', { name: /Demo Course MB 3\.1/ })
    await expect(row).toBeVisible()
    await expect(row.getByText('L3 · P1×2')).toBeVisible()
    await row.getByRole('button', { name: 'Demo Course MB 3.1' }).click()
    const drawer = page.getByRole('dialog')
    await expect(drawer.getByText('Group A').first()).toBeVisible()
    await expect(drawer.getByText('Group B').first()).toBeVisible()
    await page.keyboard.press('Escape')

    // 2. a brand-new course with a tutorial and a practical
    await page.getByRole('button', { name: 'Add subjects for a class' }).click()
    await expect(dialog.getByRole('row', { name: /Demo Course MB 3\.1/ })).toBeVisible()
    await dialog.getByRole('button', { name: 'New course' }).click()
    await dialog.getByLabel('Course name').fill('Demo Brand Lab')
    await dialog.getByLabel('Code', { exact: true }).fill('MB 3.9')
    await dialog.getByLabel('Lecture periods a week for Demo Brand Lab').fill('2')
    await dialog.getByLabel('Tutorial periods a week for Demo Brand Lab').fill('1')
    await dialog.getByLabel('Practical periods a week for Demo Brand Lab').fill('1')
    await dialog.getByRole('button', { name: 'Check' }).click()
    await expect(dialog.getByText('1 new course', { exact: true })).toBeVisible()
    await dialog.getByRole('button', { name: 'Save subjects' }).click()
    await expect(dialog).toBeHidden()
    const brand = page.getByRole('row', { name: /Demo Brand Lab/ })
    await expect(brand).toBeVisible()
    await expect(brand.getByText(/L2 · T.* · P1×2/)).toBeVisible()

    // 3. a subject that is already set up: Who attends is text, only the periods change
    await page.getByRole('button', { name: 'Add subjects for a class' }).click()
    const mb = dialog.getByRole('row', { name: /Demo Course MB 3\.1/ })
    await expect(mb).toBeVisible()
    await expect(
      dialog.getByRole('combobox', { name: /Who attends Demo Course MB 3\.1/ }),
    ).toHaveCount(0)
    await expect(mb.getByText('Everyone in the class')).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Check' })).toBeDisabled()
    await expect(
      dialog.getByText('Change a number, or tick or add a subject, to check.'),
    ).toBeVisible()
    // a bad number is marked on its box and blocks Check; fixing it clears the mark
    const lecture = dialog.getByLabel('Lecture periods a week for Demo Course MB 3.1')
    await lecture.fill('25')
    await expect(lecture).toHaveAttribute('aria-invalid', 'true')
    await expect(
      dialog.getByText('Lecture periods: use a whole number from 0 to 20.'),
    ).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Check' })).toBeDisabled()
    await lecture.fill('4')
    await expect(lecture).not.toHaveAttribute('aria-invalid', 'true')
    const checking = page.waitForRequest((r) => r.url().includes('/course-plan/preview'))
    await dialog.getByRole('button', { name: 'Check' }).click()
    const sent = (await checking).postDataJSON()
    expect(sent.rows).toHaveLength(1) // only the changed subject is sent
    expect(sent.rows[0].offering_id).toBeTruthy()
    expect(sent.rows[0].fingerprint).toBeTruthy()
    expect(sent.rows[0].lecture_periods).toBe(4)
    expect(sent.rows[0].tutorial_periods).toBeNull()
    await expect(dialog.getByText('1 to change')).toBeVisible()
    await dialog.getByRole('button', { name: 'Save subjects' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByText('1 changed')).toBeVisible()
    await expect(
      page.getByRole('row', { name: /Demo Course MB 3\.1/ }).getByText(/L4/),
    ).toBeVisible()

    // it can be undone from Recent imports (the API behind that screen)
    const imports = await (await request.get('/api/imports')).json()
    expect(JSON.stringify(imports)).toContain('course_plan')
  } finally {
    // clean up: the subjects, then the class, programme and courses (runs after a failure too)
    const offerings = await (await request.get(`/api/terms/${term}/offerings`)).json()
    for (const o of offerings)
      if (made.cohort && o.cohort_ids.includes(made.cohort))
        await request.delete(`/api/offerings/${o.id}`)
    if (made.cohort) await request.delete(`/api/cohorts/${made.cohort}`)
    if (made.prog) await request.delete(`/api/programmes/${made.prog}`)
    const all = await (await request.get('/api/courses')).json()
    for (const c of all)
      if (c.id === made.course || c.code === 'MB 3.9') await request.delete(`/api/courses/${c.id}`)
  }
})

function DPL_CLASS() {
  return /DPL Sem III/
}
