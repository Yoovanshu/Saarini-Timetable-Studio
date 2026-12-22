/** Placeholder and not-found pages. */
import { Compass, Construction } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/common/EmptyState'
import { PageHeader } from '@/components/common/PageHeader'
import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'

export function ComingSoon({ title }: { title: string }) {
  return (
    <div>
      <PageHeader title={title} />
      <div className="rounded-xl bg-surface">
        <EmptyState
          icon={Construction}
          title={copy.empty.comingTitle}
          body={copy.empty.comingBody}
        />
      </div>
    </div>
  )
}

export function NotFound() {
  return (
    <EmptyState
      icon={Compass}
      title={copy.errors.notFoundTitle}
      body={copy.errors.notFoundBody}
      action={
        <Button asChild>
          <Link to="/">{copy.errors.goHome}</Link>
        </Button>
      }
    />
  )
}
