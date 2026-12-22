/** Toast notifications (sonner) styled with tokens. Mount <Toaster /> once in the app root. */
import {
  CircleCheckIcon,
  InfoIcon,
  Loader2Icon,
  OctagonXIcon,
  TriangleAlertIcon,
} from 'lucide-react'
import { Toaster as Sonner, type ToasterProps } from 'sonner'

const Toaster = ({ ...props }: ToasterProps) => {
  return (
    <Sonner
      theme="light"
      position="bottom-center"
      className="toaster group"
      icons={{
        success: <CircleCheckIcon className="size-4 text-success" />,
        info: <InfoIcon className="size-4 text-primary-text" />,
        warning: <TriangleAlertIcon className="size-4 text-warning" />,
        error: <OctagonXIcon className="size-4 text-clash" />,
        loading: <Loader2Icon className="size-4 animate-spin" />,
      }}
      style={
        {
          '--normal-bg': 'var(--n-900)',
          '--normal-text': 'var(--surface)',
          '--normal-border': 'transparent',
          '--border-radius': '8px',
        } as React.CSSProperties
      }
      toastOptions={{ classNames: { toast: 'font-sans text-sm shadow-menu' } }}
      {...props}
    />
  )
}

export { Toaster }
