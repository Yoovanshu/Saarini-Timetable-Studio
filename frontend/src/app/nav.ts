/** The sidebar and command palette share this list of pages (spec 11.2). */
import {
  BookOpen,
  Building2,
  CalendarRange,
  FileDown,
  GraduationCap,
  House,
  Layers,
  ChartColumn,
  CircleHelp,
  Settings,
  UserRound,
  Users,
  type LucideIcon,
} from 'lucide-react'

import { copy } from '@/lib/copy'

export type NavItem = { to: string; label: string; icon: LucideIcon; keywords?: string }

export const NAV: NavItem[] = [
  { to: '/', label: copy.nav.home, icon: House, keywords: 'start checklist dashboard' },
  { to: '/timetable', label: copy.nav.timetable, icon: CalendarRange, keywords: 'grid schedule' },
  {
    to: '/offerings',
    label: copy.nav.offerings,
    icon: Users,
    keywords: 'offerings courses teachers',
  },
  { to: '/classes', label: copy.nav.classes, icon: GraduationCap, keywords: 'cohorts electives' },
  { to: '/teachers', label: copy.nav.teachers, icon: UserRound, keywords: 'faculty staff' },
  { to: '/halls', label: copy.nav.halls, icon: Building2, keywords: 'rooms buildings' },
  { to: '/courses', label: copy.nav.courses, icon: BookOpen, keywords: 'catalogue papers' },
  { to: '/rules', label: copy.nav.rules, icon: Layers, keywords: 'constraints preferences' },
  { to: '/import-export', label: copy.nav.importExport, icon: FileDown, keywords: 'excel pdf' },
  { to: '/reports', label: copy.nav.reports, icon: ChartColumn, keywords: 'workload utilisation' },
  { to: '/settings', label: copy.nav.settings, icon: Settings, keywords: 'backups' },
  { to: '/help', label: copy.nav.help, icon: CircleHelp, keywords: 'guide shortcuts how to' },
]
