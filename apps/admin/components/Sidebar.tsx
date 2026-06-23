'use client';
import { usePathname } from 'next/navigation';
import Link from 'next/link';
import {
  LayoutDashboard,
  BookOpen,
  ClipboardList,
  Pencil,
  Settings,
  Stethoscope,
  FlaskConical,
} from 'lucide-react';

const NAV_ITEMS = [
  { href: '/',              Icon: LayoutDashboard, label: 'Dashboard' },
  { href: '/knowledge',    Icon: BookOpen,         label: 'Knowledge Base' },
  { href: '/audit-logs',   Icon: ClipboardList,    label: 'Audit Logs' },
  { href: '/review-queue', Icon: Pencil,           label: 'Review Queue', badge: true },
  { href: '/settings',     Icon: Settings,         label: 'Settings' },
];

export function Sidebar({ pendingCount }: { pendingCount?: number }) {
  const pathname = usePathname();

  return (
    <nav className="sidebar" aria-label="Admin navigation">
      <div className="sidebar-logo">
        <div className="sidebar-logo-icon">
          <Stethoscope size={18} color="white" />
        </div>
        <div>
          <div className="sidebar-logo-text">MedRAG Admin</div>
          <div className="sidebar-logo-sub">Doctor Portal</div>
        </div>
      </div>

      <div className="sidebar-nav">
        <div className="sidebar-section-label">Navigation</div>
        {NAV_ITEMS.map((item) => {
          const isActive = item.href === '/' ? pathname === '/' : pathname.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`nav-item ${isActive ? 'active' : ''}`}
            >
              <item.Icon size={15} className="nav-item-icon" />
              {item.label}
              {item.badge && pendingCount && pendingCount > 0 ? (
                <span className="nav-badge">{pendingCount > 99 ? '99+' : pendingCount}</span>
              ) : null}
            </Link>
          );
        })}
      </div>

      <div className="sidebar-footer">
        <div className="nav-item text-muted text-xs" style={{ pointerEvents: 'none' }}>
          <FlaskConical size={13} className="nav-item-icon" />
          Local Dev · Ollama
        </div>
      </div>
    </nav>
  );
}
