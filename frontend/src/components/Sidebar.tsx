import type { Role } from '../types/roles';

export interface NavItem {
  label: string;
  path: string;
  /** Roles allowed to see this item; hidden for everyone else. */
  roles: Role[];
}

const ALL_ROLES: Role[] = [
  'principal',
  'admin_finance',
  'teacher',
  'enrolled_parent',
  'prospective_parent',
];

/**
 * Base navigation (P-6.1). Paths are placeholders until the routes land in
 * later Phase 6 prompts — no business logic here.
 */
export const NAV_ITEMS: NavItem[] = [
  { label: 'Dashboard', path: '/', roles: ALL_ROLES },
  {
    label: 'Leads',
    path: '/leads',
    roles: ['principal', 'admin_finance', 'teacher'],
  },
  {
    label: 'Enrollment',
    path: '/enrollment',
    roles: ['principal', 'admin_finance', 'teacher'],
  },
  {
    label: 'Student Bios',
    path: '/students',
    roles: ['principal', 'admin_finance', 'enrolled_parent'],
  },
  {
    label: 'Guardians',
    path: '/guardians',
    roles: ['principal', 'admin_finance', 'enrolled_parent'],
  },
  {
    label: 'Announcements',
    path: '/announcements',
    roles: ['principal', 'admin_finance', 'teacher', 'enrolled_parent'],
  },
  {
    label: 'Feedback',
    path: '/feedback',
    roles: ['principal', 'admin_finance', 'enrolled_parent'],
  },
  {
    label: 'My Ledger',
    path: '/billing/ledger',
    roles: ['enrolled_parent', 'admin_finance', 'principal'],
  },
  {
    label: 'Pay a Bill',
    path: '/billing/pay',
    roles: ['enrolled_parent', 'admin_finance'],
  },
  {
    label: 'Verify Payments',
    path: '/billing/verify',
    roles: ['admin_finance', 'principal'],
  },
  {
    label: 'Cash Flow',
    path: '/billing/cashflow',
    roles: ['admin_finance', 'principal'],
  },
  {
    label: 'Inquiry',
    path: '/inquiry',
    roles: ['prospective_parent'],
  },
];

export function visibleNavItems(role: Role): NavItem[] {
  return NAV_ITEMS.filter((item) => item.roles.includes(role));
}

interface SidebarProps {
  role: Role;
  activePath: string;
  onNavigate: (path: string) => void;
}

/** Role-aware sidebar: only renders nav items the role is allowed to see. */
export function Sidebar({ role, activePath, onNavigate }: SidebarProps) {
  const items = visibleNavItems(role);
  return (
    <aside className="flex w-64 shrink-0 flex-col bg-slate-900 text-slate-100">
      <div className="border-b border-slate-700 px-4 py-4">
        <p className="text-sm font-semibold uppercase tracking-wide">PPLS-CARE</p>
        <p className="text-xs text-slate-400">Admissions · Billing · Engagement</p>
      </div>
      <nav className="flex-1 space-y-1 px-2 py-3">
        {items.map((item) => (
          <button
            key={item.path}
            type="button"
            onClick={() => onNavigate(item.path)}
            className={`block w-full rounded px-3 py-2 text-left text-sm ${
              item.path === activePath
                ? 'bg-slate-700 font-semibold text-white'
                : 'text-slate-300 hover:bg-slate-800 hover:text-white'
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>
    </aside>
  );
}
