/** Unit tests for the M.Com screens' pure parts: presets with automatic groups, and the audience
 * builder keeping tracks (dropping them would silently widen who attends). */
import { clean } from '@/components/common/AudienceBuilder'
import type { CohortDetail } from '@/features/classes/api'
import { applyPreset, autoDefaults, blankBatch, blankComponent } from '@/features/offerings/presets'

const cohort = { id: 7, sections: [], group_sets: [] } as unknown as CohortDetail

describe('audience terms', () => {
  it('keeps tracks and drops empty filters', () => {
    expect(clean({ cohort: 1, tracks: ['T1'], sections: [], electives: ['F3'] })).toEqual({
      cohort: 1,
      tracks: ['T1'],
      electives: ['F3'],
    })
    expect(clean({ cohort: 1, tracks: [] })).toEqual({ cohort: 1 })
  })
})

describe('automatic group presets', () => {
  it('tutorials start with the tutorial defaults and no hand-made batches', () => {
    const parts = applyPreset('lecture_auto_tutorials', cohort, undefined)
    expect(parts.map((p) => p.kind)).toEqual(['lecture', 'tutorial'])
    expect(parts[1].auto_group).toMatchObject({ mode: 'max_size', cabin: true, mix_cohorts: null })
    expect(parts[1].batches).toEqual([])
  })
  it('practicals come in pairs per lecture group, may mix classes and use the lecture teacher', () => {
    const [, prac] = applyPreset('lecture_auto_practical', cohort, undefined)
    expect(prac.auto_group).toMatchObject({ mode: 'parts', parts: 2, teacher_source: 'lecture' })
    expect(prac.chain_batches).toBe(true)
  })
  it('blank pieces are hand-made and carry the new fields', () => {
    expect(blankBatch('A', 1)).toMatchObject({ is_auto: false, chain_group: '' })
    expect(blankComponent('lecture', []).auto_group).toBeNull()
    expect(autoDefaults('tutorial', 2).periods).toBe(2)
  })
})
