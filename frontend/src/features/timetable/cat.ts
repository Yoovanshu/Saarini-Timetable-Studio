/** Categorical colour classes (1-12) written out in full so Tailwind keeps them. */
export const CAT_BAR = [
  'bg-cat-1',
  'bg-cat-1',
  'bg-cat-2',
  'bg-cat-3',
  'bg-cat-4',
  'bg-cat-5',
  'bg-cat-6',
  'bg-cat-7',
  'bg-cat-8',
  'bg-cat-9',
  'bg-cat-10',
  'bg-cat-11',
  'bg-cat-12',
]
export const CAT_TINT = [
  'bg-cat-1-tint',
  'bg-cat-1-tint',
  'bg-cat-2-tint',
  'bg-cat-3-tint',
  'bg-cat-4-tint',
  'bg-cat-5-tint',
  'bg-cat-6-tint',
  'bg-cat-7-tint',
  'bg-cat-8-tint',
  'bg-cat-9-tint',
  'bg-cat-10-tint',
  'bg-cat-11-tint',
  'bg-cat-12-tint',
]
export const CAT_TEXT = [
  'text-cat-1-text',
  'text-cat-1-text',
  'text-cat-2-text',
  'text-cat-3-text',
  'text-cat-4-text',
  'text-cat-5-text',
  'text-cat-6-text',
  'text-cat-7-text',
  'text-cat-8-text',
  'text-cat-9-text',
  'text-cat-10-text',
  'text-cat-11-text',
  'text-cat-12-text',
]

export const CAT_BORDER = [
  'border-cat-1',
  'border-cat-1',
  'border-cat-2',
  'border-cat-3',
  'border-cat-4',
  'border-cat-5',
  'border-cat-6',
  'border-cat-7',
  'border-cat-8',
  'border-cat-9',
  'border-cat-10',
  'border-cat-11',
  'border-cat-12',
]

export function catIndex(n: number | null | undefined): number {
  const v = Number(n) || 1
  return ((v - 1) % 12) + 1
}

/** Card colour for a session: by programme (default), course or first teacher. */
export function sessionColour(
  s: { colour: number; course_colour: number; teacher_ids: number[] },
  by: string,
): number {
  if (by === 'course') return catIndex(s.course_colour)
  if (by === 'teacher') return catIndex(((s.teacher_ids[0] ?? 0) % 12) + 1)
  return catIndex(s.colour)
}
