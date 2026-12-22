/** True when the window is narrow (a small laptop, a tablet, or the browser zoomed to 200%). */
import { useSyncExternalStore } from 'react'

const QUERY = '(max-width: 1100px)'

function subscribe(cb: () => void) {
  const m = window.matchMedia(QUERY)
  m.addEventListener('change', cb)
  return () => m.removeEventListener('change', cb)
}

export function useNarrow(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => false,
  )
}
