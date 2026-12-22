/** Settings sections, in menu order. */
import { copy } from '@/lib/copy'

export type SettingsSection = { path: string; label: string }

export const SETTINGS_SECTIONS: SettingsSection[] = [
  { path: 'institution', label: copy.settings.sections.institution },
  { path: 'term', label: copy.settings.sections.term },
  { path: 'time-grid', label: copy.settings.sections.timeGrid },
  { path: 'lists', label: copy.settings.sections.lists },
  { path: 'appearance', label: copy.settings.sections.appearance },
  { path: 'backups', label: copy.settings.sections.backups },
  { path: 'audit', label: copy.settings.sections.audit },
  { path: 'about', label: copy.settings.sections.about },
]
