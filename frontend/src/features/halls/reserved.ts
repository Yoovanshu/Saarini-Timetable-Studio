/**
 * Halls kept for extra tutorials (for example Pragya Bhawan). One helper: is any hall kept this
 * way? The teacher form shows its "can teach there" tick only then, so a department that does not
 * use it never sees it. Depends on: nothing.
 */
export function anyHallReserved(
  halls: { reserved_for_tutorials?: boolean }[] | undefined,
): boolean {
  return (halls ?? []).some((h) => !!h.reserved_for_tutorials)
}
