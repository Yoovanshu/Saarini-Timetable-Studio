/**
 * Structure presets for a new course offering (spec 11.4 "Who teaches what" step 3):
 * "As the course says" (the default for a new subject: a lecture, tutorials in automatic groups
 * when the course has tutorial periods, a practical in Group A and Group B when it has practical
 * periods), Lecture only, Lecture + practical (2 groups), Lecture + tutorials, Each section separately,
 * and the two automatic ones: Lecture + automatic tutorials, Lecture + automatic practical.
 * Uses the class's own practical/tutorial groups when it has them.
 */
import type { Audience, CohortDetail } from '@/features/classes/api'
import type { Course } from '@/features/master/api'

import type { BatchIn, ComponentIn } from './api'

export type Preset =
  | 'follow_course'
  | 'lecture'
  | 'lecture_practical'
  | 'lecture_tutorials'
  | 'lecture_auto_tutorials'
  | 'lecture_auto_practical'
  | 'each_section'
  | 'custom'

export type AutoGroup = NonNullable<ComponentIn['auto_group']>

/** The settings an automatic component starts with; they match the server's own defaults. */
export function autoDefaults(kind: 'tutorial' | 'practical', periods = 1): AutoGroup {
  const base: AutoGroup = {
    mode: 'max_size',
    max_size: null,
    parts: null,
    scope: 'cohort',
    mix_cohorts: null, // automatic: classes that share lectures share groups
    periods,
    block_pattern: 'auto',
    cabin: true,
    teacher_source: 'pool',
    teacher_pool: {},
  }
  if (kind === 'tutorial') return base
  return {
    ...base,
    mode: 'parts',
    parts: 2,
    scope: 'lecture_batch',
    mix_cohorts: true,
    cabin: false,
    teacher_source: 'lecture',
  }
}

export function blankBatch(
  name: string,
  periods: number,
  audience: Audience | null = null,
): BatchIn {
  return {
    name,
    audience: audience as BatchIn['audience'],
    periods_per_week: periods,
    block_pattern: 'auto',
    teacher_ids: [],
    teaching_mode: 'co_teach',
    preferred_halls: [],
    hall_lock: null,
    required_features: [],
    pins: [],
    headcount_override: null,
    is_auto: false,
    chain_group: '',
  }
}

export function blankComponent(
  kind: ComponentIn['kind'],
  batches: BatchIn[],
  autoGroup: AutoGroup | null = null,
): ComponentIn {
  return {
    kind,
    label: '',
    chain_batches: kind === 'practical',
    needs_hall: true,
    required_features: [],
    preferred_halls: [],
    auto_group: autoGroup,
    batches,
  }
}

function groupBatches(
  cohort: CohortDetail,
  kind: 'practical' | 'tutorial',
  periods: number,
): BatchIn[] {
  const set = cohort.group_sets.find((g) => g.kind === kind)
  if (!set || set.groups.length === 0)
    return [blankBatch(kind === 'practical' ? 'Practical' : 'Tutorial', periods)]
  return set.groups.map((g) => {
    const section = cohort.sections.find((s) => s.id === g.section_id)
    const term: Record<string, unknown> = {
      cohort: cohort.id,
      groups: { [String(set.id)]: [g.name] },
    }
    if (set.scope === 'per_section' && section && !section.is_hidden) term.sections = [section.name]
    const name =
      set.scope === 'per_section' && section && !section.is_hidden
        ? `${section.name} ${g.name}`
        : g.name
    return blankBatch(name, periods, { any: [term as never] })
  })
}

export function applyPreset(
  preset: Preset,
  cohort: CohortDetail | undefined,
  course: Course | undefined,
): ComponentIn[] {
  const lec = course?.default_lecture_periods || 3
  const lecture = blankComponent('lecture', [blankBatch('Whole class', lec)])
  if (preset === 'follow_course') {
    const tut = course?.default_tutorial_periods ?? 0
    const prac = course?.default_practical_periods ?? 0
    // A course whose lecture periods are 0 has no lecture; only a missing number falls back to 3.
    const own = course?.default_lecture_periods
    const noLecture = own === 0 && (tut > 0 || prac > 0)
    const parts = noLecture ? [] : [lecture]
    if (tut > 0) parts.push(blankComponent('tutorial', [], autoDefaults('tutorial', tut)))
    if (prac > 0) parts.push(blankComponent('practical', [], autoDefaults('practical', prac)))
    return parts
  }
  if (!cohort) return [lecture]
  switch (preset) {
    case 'lecture_practical':
      return [
        lecture,
        blankComponent(
          'practical',
          groupBatches(cohort, 'practical', course?.default_practical_periods || 2),
        ),
      ]
    case 'lecture_tutorials':
      return [
        lecture,
        blankComponent(
          'tutorial',
          groupBatches(cohort, 'tutorial', course?.default_tutorial_periods || 1),
        ),
      ]
    case 'lecture_auto_tutorials':
      return [
        lecture,
        blankComponent(
          'tutorial',
          [],
          autoDefaults('tutorial', course?.default_tutorial_periods || 1),
        ),
      ]
    case 'lecture_auto_practical':
      return [
        lecture,
        blankComponent(
          'practical',
          [],
          autoDefaults('practical', course?.default_practical_periods || 1),
        ),
      ]
    case 'each_section': {
      const secs = cohort.sections.filter((s) => !s.is_hidden)
      if (!secs.length) return [lecture]
      return [
        blankComponent(
          'lecture',
          secs.map((s) =>
            blankBatch(`Section ${s.name}`, lec, {
              any: [{ cohort: cohort.id, sections: [s.name] }],
            }),
          ),
        ),
      ]
    }
    default:
      return [lecture]
  }
}
