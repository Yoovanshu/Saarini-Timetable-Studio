/** The editable shape of a rule in the sentence builder, and conversion from a saved rule. */
import type { Rule } from './api'

export type RuleDraft = {
  type: string
  kind: string
  ids: number[]
  strength: string
  params: Record<string, unknown>
  note: string
}

export function draftFromRule(r: Rule): RuleDraft {
  const scope = r.scope as { kind?: string; ids?: number[] }
  return {
    type: r.type,
    kind: scope.kind ?? 'everyone',
    ids: scope.ids ?? [],
    strength: r.strength,
    params: { ...r.params },
    note: r.note,
  }
}

/** Rule types the server only accepts as a preference: "Must" is not offered for them. */
export const SOFT_ONLY_RULES: readonly string[] = ['one_hall', 'balance_days']

const ALL_STRENGTHS = ['must', 'very_high', 'high', 'medium', 'low']

/** The "How strict" choices for a rule type: everything, except Must for the preference-only types. */
export function strengthsFor(type: string): string[] {
  return SOFT_ONLY_RULES.includes(type) ? ALL_STRENGTHS.filter((s) => s !== 'must') : ALL_STRENGTHS
}

/** The strength to show: a preference-only type never shows Must (an old draft falls back to medium). */
export function strengthForType(type: string, strength: string): string {
  return strengthsFor(type).includes(strength) ? strength : 'medium'
}

/** Starting details for a type picked in the editor ("at least 4 periods a day" for balance_days). */
export function defaultParams(type: string): Record<string, unknown> {
  return type === 'balance_days' ? { min: 4 } : {}
}

/** The importance rows the Rules page shows: some wishes appear only while their limit is on. */
export function visibleGoals(
  goals: string[],
  s: {
    activity_from?: number | null
    max_teacher_gap?: number | null
    teacher_break_after?: number | null
  },
): string[] {
  return goals
    .filter((g) => g !== 'activity_halls' || (s.activity_from ?? 0) > 0)
    .filter((g) => g !== 'teacher_waits' || (s.max_teacher_gap ?? 0) > 0)
    .filter((g) => g !== 'teacher_runs' || (s.teacher_break_after ?? 0) > 0)
}

/** The choices for a "0 = off" count: Off, 2 to 8, and the saved value if it is outside that list. */
export function countChoices(current: number): number[] {
  const base = [2, 3, 4, 5, 6, 7, 8]
  return current > 0 && !base.includes(current) ? [...base, current].sort((a, b) => a - b) : base
}
