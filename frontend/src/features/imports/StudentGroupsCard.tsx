/**
 * "Student groups for a timetable" on the Import / Export page: choose a timetable, choose the
 * student sheet, download the Excel file. The sheet and the file hold names: nothing is stored
 * by Saarini and the page keeps only the chosen file until it is used.
 * Depends on: features/imports/studentGroups, features/timetable/api, features/classes/api.
 */
import { FileUp } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { Panel } from '@/components/common/Panel'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useCohorts } from '@/features/classes/api'
import { useVersions } from '@/features/timetable/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

import { collegesSentence, makeStudentGroups, summarySentence } from './studentGroups'

const AUTO = 'auto'

export function StudentGroupsCard({ termId }: { termId: number }) {
  const versions = useVersions(termId)
  const cohorts = useCohorts(termId)
  const input = useRef<HTMLInputElement>(null)
  const [version, setVersion] = useState<number | null>(null)
  const [cohort, setCohort] = useState<string>(AUTO)
  const [busy, setBusy] = useState(false)
  const list = versions.data ?? []
  const chosen = version ?? list[0]?.id ?? null

  const run = async (file: File) => {
    if (!chosen) {
      toast.error(copy.studentGroups.needTimetable)
      return
    }
    setBusy(true)
    try {
      const counts = await makeStudentGroups(
        termId,
        chosen,
        cohort === AUTO ? null : Number(cohort),
        file,
      )
      const text = summarySentence(counts)
      const options = { description: collegesSentence(counts), duration: 15000 }
      if (counts.unplacedStudents > 0 || counts.unrecognised > 0) toast.warning(text, options)
      else toast.success(text, options)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title={copy.studentGroups.title} description={copy.studentGroups.intro} className="mb-6">
      <p className="mb-4 text-[13px] text-fg-muted">{copy.studentGroups.privacy}</p>
      {list.length === 0 ? (
        <p className="text-fg-muted">{copy.studentGroups.noTimetable}</p>
      ) : (
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="sg-version">{copy.studentGroups.timetable}</Label>
            <Select
              value={chosen ? String(chosen) : undefined}
              onValueChange={(v) => setVersion(Number(v))}
            >
              <SelectTrigger id="sg-version" className="w-52">
                <SelectValue placeholder={copy.studentGroups.pickTimetable} />
              </SelectTrigger>
              <SelectContent>
                {list.map((v) => (
                  <SelectItem key={v.id} value={String(v.id)}>
                    {v.status === 'draft'
                      ? v.name
                      : `${v.name} (${copy.timetable.statuses[v.status]})`}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="sg-class">{copy.studentGroups.classLabel}</Label>
            <Select value={cohort} onValueChange={setCohort}>
              <SelectTrigger id="sg-class" className="w-64">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={AUTO}>{copy.studentGroups.classAuto}</SelectItem>
                {(cohorts.data ?? []).map((c) => (
                  <SelectItem key={c.id} value={String(c.id)}>
                    {c.display_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.xls,.ods,.csv"
            className="sr-only"
            aria-label={copy.studentGroups.sheet}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void run(f)
              e.target.value = ''
            }}
          />
          <Button variant="tonal" disabled={busy} onClick={() => input.current?.click()}>
            <FileUp />
            {busy ? copy.studentGroups.making : copy.studentGroups.make}
          </Button>
        </div>
      )}
    </Panel>
  )
}
