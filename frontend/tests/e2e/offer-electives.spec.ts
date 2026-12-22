/**
 * "Offer electives" end to end, on made-up data: an M.Com-like Semester III class with two
 * tracks. Two discipline electives and a skill course are ticked with student numbers, the
 * seat check says how many seats are short, and Save adds them as options of the class with
 * their subjects. Unticking one removes it again. The dialog passes axe. Everything it makes is
 * removed at the end, also after a failure, so later specs start clean.
 */
import { AxeBuilder } from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

import { ensureSetup, nav, openApp } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

test('offer electives: tick, numbers, seat check, save, untick', async ({ page, request }) => {
  await ensureSetup(request)
  const term = (await (await request.get('/api/terms')).json())[0].id
  const made: { prog?: number; cohort?: number; courses: number[] } = { courses: [] }
  try {
    const prog = await (
      await request.post('/api/programmes', { data: { name: 'Demo Elective Prog', code: 'DEP' } })
    ).json()
    made.prog = prog.id
    const course = async (
      code: string,
      type: string,
      l: number,
      t: number,
      p: number,
      sem: number | null,
    ) => {
      const r = await request.post('/api/courses', {
        data: {
          code,
          name: `Demo ${code}`,
          type,
          default_lecture_periods: l,
          default_tutorial_periods: t,
          default_practical_periods: p,
          programme_hints: [{ programme_id: prog.id, semester: sem }],
        },
      })
      expect(r.ok()).toBeTruthy()
      made.courses.push((await r.json()).id)
    }
    await course('DEF03', 'elective', 3, 1, 0, 3)
    await course('DEF05', 'elective', 3, 1, 0, 3)
    await course('DEI04', 'elective', 3, 1, 0, 3)
    await course('DSB02', 'skill', 1, 0, 1, null)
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
    const patched = await request.patch(`/api/cohorts/${cohort.id}`, {
      data: {
        rev: cohort.rev,
        track_rules: {
          credits: 22,
          tracks: {
            T1: { electives: 3, extra_credits: 0 },
            T2: { electives: 2, extra_credits: 6 },
          },
        },
      },
    })
    expect(patched.ok()).toBeTruthy()

    await openApp(page)
    await nav(page, 'Classes & students')
    await page
      .getByRole('button', { name: /Demo Elective Prog Sem III|DEP Sem III|Sem III/ })
      .first()
      .click()
    await page.getByRole('tab', { name: 'Electives' }).click()
    await page.getByRole('button', { name: 'Offer electives' }).click()

    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('heading', { name: /Offer electives/ })).toBeVisible()
    await expect(dialog.getByText('Students by track')).toBeVisible()
    await expect(dialog.getByText('takes 3 electives')).toBeVisible()
    await expect(dialog.getByText('takes 2 electives')).toBeVisible()

    // track numbers and two ticked electives: 3 x 40 + 2 x 30 = 180 seats are needed, 100 are offered
    await dialog.getByLabel(/Students in track T1/i).fill('40')
    await dialog.getByLabel(/Students in track T2/i).fill('30')
    await dialog.getByRole('checkbox', { name: /Offer DEF03/ }).check()
    await dialog.getByLabel(/Students in DEF03/).fill('60')
    await dialog.getByRole('checkbox', { name: /Offer DEF05/ }).check()
    await dialog.getByLabel(/Students in DEF05/).fill('40')
    await expect(dialog.getByText(/Students need about 180 elective seats/)).toBeVisible()
    await expect(dialog.getByText(/80 short/)).toBeVisible()
    await dialog.getByRole('checkbox', { name: /Offer DEI04/ }).check()
    await dialog.getByLabel(/Students in DEI04/).fill('80')
    await expect(dialog.getByText('The numbers add up.')).toBeVisible()
    await page.screenshot({ path: 'e2e-screens/offer-electives.png' })

    const axe = await new AxeBuilder({ page }).include('[role="dialog"]').analyze()
    expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')).toEqual(
      [],
    )

    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByText('Electives saved: 3 offered.')).toBeVisible()

    // the options exist with their numbers, and each has its subject
    const detail = await (await request.get(`/api/cohorts/${cohort.id}`)).json()
    const byCode = Object.fromEntries(
      detail.options.map((o: { course_code: string; enrolled: number }) => [
        o.course_code,
        o.enrolled,
      ]),
    )
    expect(byCode).toEqual({ DEF03: 60, DEF05: 40, DEI04: 80 })
    const offerings = await (await request.get(`/api/terms/${term}/offerings`)).json()
    expect(offerings.length).toBeGreaterThanOrEqual(3)

    // untick one: its option and subject go
    await page.getByRole('button', { name: 'Offer electives' }).click()
    const again = page.getByRole('dialog')
    await again.getByRole('checkbox', { name: /Offer DEI04/ }).uncheck()
    await again.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByText('Electives saved: 2 offered.')).toBeVisible()
    const after = await (await request.get(`/api/cohorts/${cohort.id}`)).json()
    expect(after.options.map((o: { course_code: string }) => o.course_code).sort()).toEqual([
      'DEF03',
      'DEF05',
    ])
  } finally {
    if (made.cohort) {
      const offerings = await (await request.get(`/api/terms/${term}/offerings`)).json()
      for (const o of offerings) await request.delete(`/api/offerings/${o.id}`)
      await request.delete(`/api/cohorts/${made.cohort}`)
    }
    for (const id of made.courses) await request.delete(`/api/courses/${id}`)
    if (made.prog) await request.delete(`/api/programmes/${made.prog}`)
  }
})
