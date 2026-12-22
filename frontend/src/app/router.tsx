/** Route table. Everything sits behind SetupGate; settings sections are nested routes. */
import { createBrowserRouter, Navigate } from 'react-router'

import { HomePage } from '@/features/home/HomePage'
import { AuditSettings } from '@/features/settings/AuditSettings'
import { BackupsSettings } from '@/features/settings/BackupsSettings'
import { ListsSettings } from '@/features/settings/ListsSettings'
import {
  AboutSettings,
  AppearanceSettings,
  InstitutionSettings,
  TermSettings,
  TimeGridSettings,
} from '@/features/settings/pages'
import { SettingsLayout } from '@/features/settings/SettingsLayout'

import { SetupGate } from './SetupGate'
import { AppShell } from './layout/AppShell'
import { NotFound } from './pages'

export const router = createBrowserRouter([
  {
    element: <SetupGate />,
    children: [
      {
        element: <AppShell />,
        children: [
          { path: '/', element: <HomePage /> },
          {
            path: '/timetable',
            lazy: async () => ({
              Component: (await import('@/features/timetable/TimetablePage')).TimetablePage,
            }),
          },
          {
            path: '/offerings',
            lazy: async () => ({
              Component: (await import('@/features/offerings/OfferingsPage')).OfferingsPage,
            }),
          },
          {
            path: '/classes',
            lazy: async () => ({
              Component: (await import('@/features/classes/ClassesPage')).ClassesPage,
            }),
          },
          {
            path: '/teachers',
            lazy: async () => ({
              Component: (await import('@/features/teachers/TeachersPage')).TeachersPage,
            }),
          },
          {
            path: '/halls',
            lazy: async () => ({
              Component: (await import('@/features/halls/HallsPage')).HallsPage,
            }),
          },
          {
            path: '/courses',
            lazy: async () => ({
              Component: (await import('@/features/courses/CoursesPage')).CoursesPage,
            }),
          },
          {
            path: '/rules',
            lazy: async () => ({
              Component: (await import('@/features/rules/RulesPage')).RulesPage,
            }),
          },
          {
            path: '/import-export',
            lazy: async () => ({
              Component: (await import('@/features/imports/ImportExportPage')).ImportExportPage,
            }),
          },
          {
            path: '/reports',
            lazy: async () => ({
              Component: (await import('@/features/reports/ReportsPage')).ReportsPage,
            }),
          },
          {
            path: '/help',
            lazy: async () => ({ Component: (await import('@/features/help/HelpPage')).HelpPage }),
          },
          {
            path: '/settings',
            element: <SettingsLayout />,
            children: [
              { index: true, element: <Navigate to="institution" replace /> },
              { path: 'institution', element: <InstitutionSettings /> },
              { path: 'term', element: <TermSettings /> },
              { path: 'time-grid', element: <TimeGridSettings /> },
              { path: 'lists', element: <ListsSettings /> },
              { path: 'appearance', element: <AppearanceSettings /> },
              { path: 'backups', element: <BackupsSettings /> },
              { path: 'audit', element: <AuditSettings /> },
              { path: 'about', element: <AboutSettings /> },
            ],
          },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
])
