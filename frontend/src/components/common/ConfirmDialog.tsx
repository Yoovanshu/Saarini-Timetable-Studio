/**
 * Confirmation dialog that names the action ("Restore backup", not "OK").
 * Optionally asks the user to type a word (e.g. RESTORE) before the action is enabled.
 */
import { useState, type ReactNode } from 'react'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { copy } from '@/lib/copy'

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  body,
  actionLabel,
  onConfirm,
  destructive,
  typeToConfirm,
  typeLabel,
  busy,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  body: ReactNode
  actionLabel: string
  onConfirm: () => void
  destructive?: boolean
  typeToConfirm?: string
  typeLabel?: string
  busy?: boolean
}) {
  const [typed, setTyped] = useState('')
  const ready = !typeToConfirm || typed.trim() === typeToConfirm
  return (
    <AlertDialog
      open={open}
      onOpenChange={(o) => {
        if (!o) setTyped('')
        onOpenChange(o)
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="text-fg-muted">{body}</div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        {typeToConfirm && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="confirm-word">{typeLabel}</Label>
            <Input
              id="confirm-word"
              autoComplete="off"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
            />
          </div>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel>{copy.common.cancel}</AlertDialogCancel>
          <AlertDialogAction
            disabled={!ready || busy}
            variant={destructive ? 'danger' : 'default'}
            onClick={(e) => {
              e.preventDefault()
              if (ready) onConfirm()
            }}
          >
            {actionLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
