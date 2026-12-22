/** In-app help (spec 16): short answers for everyday jobs and the keyboard shortcuts. */
import { PageHeader } from '@/components/common/PageHeader'
import { Panel } from '@/components/common/Panel'
import { copy } from '@/lib/copy'

export function ShortcutList() {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2">
      {copy.help.shortcutList.map(([keys, what]) => (
        <div key={keys} className="contents">
          <dt>
            <kbd className="rounded-md bg-surface-3 px-2 py-0.5 font-mono text-xs text-ink">
              {keys}
            </kbd>
          </dt>
          <dd className="text-fg">{what}</dd>
        </div>
      ))}
    </dl>
  )
}

export function HelpPage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={copy.help.title} description={copy.help.intro} />
      <div className="grid max-w-5xl gap-4 md:grid-cols-2">
        {copy.help.topics.map((t) => (
          <section key={t.title} className="rounded-xl bg-surface p-5">
            <h2 className="mb-1.5 text-base font-medium text-ink">{t.title}</h2>
            <p className="text-fg-muted">{t.body}</p>
          </section>
        ))}
      </div>
      <Panel title={copy.help.shortcuts} className="max-w-5xl">
        <ShortcutList />
      </Panel>
    </div>
  )
}
