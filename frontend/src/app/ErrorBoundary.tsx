/** Catches render errors so one broken page never blanks the whole app. */
import { Component, type ErrorInfo, type ReactNode } from 'react'
import { TriangleAlert } from 'lucide-react'

import { EmptyState } from '@/components/common/EmptyState'
import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'

type State = { error: Error | null }

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Saarini page error', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <EmptyState
        icon={TriangleAlert}
        title={copy.errors.pageTitle}
        body={copy.errors.pageBody}
        action={<Button onClick={() => window.location.reload()}>{copy.common.reload}</Button>}
      />
    )
  }
}
