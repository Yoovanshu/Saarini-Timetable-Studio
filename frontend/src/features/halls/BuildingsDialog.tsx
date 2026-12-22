/** Manage buildings: add, rename, reorder by name, delete (halls keep no building). */
import { Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  type Building,
  useBuildings,
  useDeleteBuilding,
  useSaveBuilding,
} from '@/features/master/api'
import { copy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'

function Row({ b }: { b: Building }) {
  const [name, setName] = useState(b.name)
  const save = useSaveBuilding()
  const del = useDeleteBuilding()
  const fail = (e: unknown) => toast.error(errorMessage(e))
  return (
    <li className="flex items-center gap-2">
      <Input
        value={name}
        aria-label={copy.halls.buildingName}
        onChange={(e) => setName(e.target.value)}
        onBlur={() =>
          name.trim() &&
          name !== b.name &&
          save.mutate({ id: b.id, body: { rev: b.rev, name: name.trim() } }, { onError: fail })
        }
      />
      <Button
        variant="subtle"
        size="icon-sm"
        aria-label={`${copy.common.delete} ${b.name}`}
        onClick={() => del.mutate(b.id, { onError: fail })}
      >
        <Trash2 />
      </Button>
    </li>
  )
}

export function BuildingsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const { data } = useBuildings()
  const save = useSaveBuilding()
  const [name, setName] = useState('')
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{copy.halls.buildingsTitle}</DialogTitle>
          <DialogDescription>{copy.halls.buildingsIntro}</DialogDescription>
        </DialogHeader>
        <ul className="flex flex-col gap-2">
          {(data ?? []).map((b) => (
            <Row key={`${b.id}-${b.rev}`} b={b} />
          ))}
        </ul>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (!name.trim()) return
            save.mutate(
              { body: { name: name.trim() } },
              { onSuccess: () => setName(''), onError: (er) => toast.error(errorMessage(er)) },
            )
          }}
        >
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={copy.halls.buildingName}
            aria-label={copy.halls.buildingName}
          />
          <Button type="submit" variant="tonal" disabled={!name.trim()}>
            <Plus />
            {copy.halls.addBuilding}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  )
}
