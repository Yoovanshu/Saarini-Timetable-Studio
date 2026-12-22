/**
 * The same three buttons wherever a list can be filled in bulk: download a template, upload
 * a file or paste rows (opens the import wizard), and download the list. Used on Halls,
 * Teachers, Courses, the Classes electives tab and Who teaches what, so every page matches.
 * Depends on: features/imports/ImportWizard.
 */
import { ClipboardPaste, Download, FileSpreadsheet } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { copy } from '@/lib/copy'

import { ImportWizard } from './ImportWizard'

export function BulkButtons({
  entity,
  termId,
  size = 'default',
}: {
  entity: string
  termId?: number
  size?: 'default' | 'sm'
}) {
  const [open, setOpen] = useState(false)
  const label = copy.imports.entities[entity] ?? entity
  const scoped = termId ? `?term_id=${termId}` : ''
  return (
    <>
      <Button variant="outline" size={size} asChild>
        <a
          href={`/api/imports/templates/${entity}`}
          download
          aria-label={`${copy.imports.bulkTemplate}: ${label}`}
        >
          <Download />
          {copy.imports.bulkTemplate}
        </a>
      </Button>
      <Button
        variant="outline"
        size={size}
        onClick={() => setOpen(true)}
        aria-label={`${copy.imports.bulkUpload}: ${label}`}
      >
        <ClipboardPaste />
        {copy.imports.bulkUpload}
      </Button>
      <Button variant="outline" size={size} asChild>
        <a
          href={`/api/exports/${entity}${scoped}`}
          download
          aria-label={`${copy.imports.bulkDownload}: ${label}`}
        >
          <FileSpreadsheet />
          {copy.imports.bulkDownload}
        </a>
      </Button>
      {open && <ImportWizard entity={entity} termId={termId} open onOpenChange={setOpen} />}
    </>
  )
}
