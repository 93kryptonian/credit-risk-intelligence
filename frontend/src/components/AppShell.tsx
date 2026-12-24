import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { BarChart3, ClipboardList, FilePlus2, Gauge, Info, LayoutDashboard, ListChecks, LogOut, Menu, ShieldCheck, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/auth/AuthContext'
import { cn } from '@/lib/utils'

interface NavItem {
  to: string
  label: string
  icon: React.ComponentType<{ className?: string }>
  roles?: string[]
  end?: boolean
}

const NAV: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/queue', label: 'Review queue', icon: ListChecks },
  { to: '/applications', label: 'Applications', icon: ClipboardList },
  { to: '/applications/new', label: 'New application', icon: FilePlus2, roles: ['analyst'] },
  { to: '/portfolio', label: 'Portfolio', icon: BarChart3 },
  { to: '/models', label: 'About the models', icon: Gauge },
  { to: '/admin', label: 'Administration', icon: ShieldCheck, roles: ['administrator'] },
]

export function AppShell() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const items = NAV.filter((n) => !n.roles || (user && n.roles.includes(user.role)))

  const nav = (
    <nav className="flex flex-col gap-0.5 px-3" aria-label="Main">
      {items.map((n) => (
        <NavLink
          key={n.to}
          to={n.to}
          end={n.end || n.to === '/applications'}
          onClick={() => setOpen(false)}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors',
              isActive ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground' : 'text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
            )
          }
        >
          <n.icon className="size-4" />
          {n.label}
        </NavLink>
      ))}
    </nav>
  )

  return (
    <div className="flex min-h-screen">
      <aside
        className={cn(
          'fixed inset-y-0 left-0 z-40 flex w-60 flex-col bg-sidebar py-4 text-sidebar-foreground transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0',
          open ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="mb-6 flex items-center justify-between px-6">
          <div>
            <p className="text-sm font-semibold tracking-tight text-sidebar-accent-foreground">CreditRisk Intelligence</p>
            <p className="text-xs text-sidebar-foreground/60">Application review</p>
          </div>
          <Button variant="ghost" size="icon-sm" className="text-sidebar-foreground lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu">
            <X />
          </Button>
        </div>
        {nav}
        <div className="mt-auto space-y-3 px-6 pt-6 text-xs text-sidebar-foreground/70">
          <div className="flex items-start gap-2 rounded-md bg-sidebar-accent/60 p-2.5">
            <Info className="mt-0.5 size-3.5 shrink-0" />
            <p>Demonstration data. Not validated for real lending decisions.</p>
          </div>
          <div>
            <p className="text-sm font-medium text-sidebar-accent-foreground" data-testid="current-user">
              {user?.display_name}
            </p>
            <p className="capitalize">{user?.role}</p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="-ml-2 text-sidebar-foreground hover:text-sidebar-accent-foreground"
            onClick={() => {
              logout()
              navigate('/login')
            }}
          >
            <LogOut /> Sign out
          </Button>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b bg-card px-4 py-2.5 lg:hidden">
          <Button variant="ghost" size="icon" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <span className="text-sm font-semibold">CreditRisk Intelligence</span>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
        <footer className="border-t px-6 py-3 text-xs text-muted-foreground">
          Estimates come from models trained on a public competition dataset and are not validated for real lending decisions. All applications shown
          here are synthetic demonstration records.
        </footer>
      </div>
    </div>
  )
}
