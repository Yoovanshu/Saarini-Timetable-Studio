/** Unit tests for the new timetable rules on the Rules page, the rule editor and "Set up this term". */
import { ruleLines } from '@/features/classes/standard-setup'
import {
  countChoices,
  defaultParams,
  strengthForType,
  strengthsFor,
  visibleGoals,
} from '@/features/rules/draft'
import { copy } from '@/lib/copy'

describe('rule editor strengths', () => {
  it('offers Must for the older rule types', () => {
    for (const t of ['time_window', 'max_consecutive', 'home_building'])
      expect(strengthsFor(t)).toContain('must')
  })
  it('does not offer Must for stay-in-one-hall or spread-over-the-week', () => {
    for (const t of ['one_hall', 'balance_days']) {
      expect(strengthsFor(t)).not.toContain('must')
      expect(strengthsFor(t)).toEqual(['very_high', 'high', 'medium', 'low'])
    }
  })
  it('shows an old Must draft of those types as medium', () => {
    expect(strengthForType('one_hall', 'must')).toBe('medium')
    expect(strengthForType('one_hall', 'high')).toBe('high')
    expect(strengthForType('time_window', 'must')).toBe('must')
  })
  it('starts the spread rule at 4 periods and the others with no details', () => {
    expect(defaultParams('balance_days')).toEqual({ min: 4 })
    expect(defaultParams('one_hall')).toEqual({})
  })
  it('has plain names and issue labels for the new types', () => {
    expect(copy.rules.types.one_hall).toBeTruthy()
    expect(copy.rules.types.balance_days).toBeTruthy()
    expect(copy.timetable.issueTypes.teacher_run).toBe('Teachers teaching too long without a break')
    expect(copy.timetable.issueTypes.one_hall).toBe('Class in several halls')
    expect(copy.timetable.issueTypes.class_balance).toBe('Uneven days')
  })
})

describe('importance rows on the Rules page', () => {
  const goals = ['teacher_waits', 'teacher_runs', 'activity_halls', 'spread']
  it('hides the optional rows while their settings are off', () => {
    expect(visibleGoals(goals, { teacher_break_after: 0 })).toEqual(['spread'])
  })
  it('shows the teacher-break row only when the break setting is on', () => {
    expect(visibleGoals(goals, { teacher_break_after: 2 })).toEqual(['teacher_runs', 'spread'])
    expect(visibleGoals(goals, { teacher_break_after: 2, max_teacher_gap: 2 })).toEqual([
      'teacher_waits',
      'teacher_runs',
      'spread',
    ])
  })
  it('does not depend on the run cap or the day cap', () => {
    const s = { teacher_break_after: 0, teacher_run_max: 4, teacher_day_soft: 5 }
    expect(visibleGoals(goals, s)).not.toContain('teacher_runs')
  })
  it('has a plain label for the new importance row', () => {
    expect(copy.rules.goals.teacher_runs).toBe('Give teachers a break after long runs of classes')
  })
})

describe('teacher count choices', () => {
  it('lists 2 to 8 and keeps a saved value outside that list', () => {
    expect(countChoices(0)).toEqual([2, 3, 4, 5, 6, 7, 8])
    expect(countChoices(4)).toEqual([2, 3, 4, 5, 6, 7, 8])
    expect(countChoices(12)).toEqual([2, 3, 4, 5, 6, 7, 8, 12])
    expect(countChoices(1)).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
  })
})

describe('set up this term: standard rules lines', () => {
  it('prints nothing when no rules were added', () => {
    expect(ruleLines([])).toEqual([])
    expect(ruleLines(undefined)).toEqual([])
  })
  it('prints one plain line per programme', () => {
    expect(
      ruleLines([
        { programme_name: 'MBA (International Business)', summary: 'Standard MBA rules: 3 added' },
        { programme_name: 'MBA (Human Resources)', summary: 'Standard MBA rules: already there' },
      ]),
    ).toEqual([
      'MBA (International Business): Standard MBA rules: 3 added',
      'MBA (Human Resources): Standard MBA rules: already there',
    ])
  })
})
