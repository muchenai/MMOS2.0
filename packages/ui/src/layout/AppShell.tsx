import { useEffect, useState, type ReactNode } from "react";

export interface NavigationItem {
  key: string;
  label: string;
  icon?: ReactNode;
  children?: NavigationItem[];
}

interface Props {
  title: string;
  currentLabel?: string;
  displayName: string;
  items: NavigationItem[];
  activeKey: string;
  onNavigate: (key: string) => void;
  onLogout: () => void;
  logoutLoading?: boolean;
  children: ReactNode;
}

export function AppShell({
  title,
  currentLabel,
  displayName,
  items,
  activeKey,
  onNavigate,
  onLogout,
  logoutLoading,
  children,
}: Props) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const initial = displayName.trim().slice(0, 1) || "用";
  const navigate = (key: string) => {
    onNavigate(key);
    setMobileOpen(false);
  };
  return (
    <>
      <a className="erp-skip-link" href="#main-content">
        跳至主要内容
      </a>
      <div className="app-shell erp-shell">
        <aside
          className={`sidebar erp-mobile-navigation ${mobileOpen ? "is-open" : ""}`}
        >
          <div className="brand-lockup">
            <span className="company-logo-icon" role="img" aria-label="公司标识" />
            <div className="brand-wordmark">
              <strong>
                MMOS <span>2.0</span>
              </strong>
              <small>运营中台</small>
            </div>
            <button
              className="icon-button mobile-close"
              type="button"
              aria-label="关闭导航"
              onClick={() => setMobileOpen(false)}
            >
              <CloseIcon />
            </button>
          </div>
          <div className="workspace-switcher">
            <span className="workspace-dot" />
            运营工作区
          </div>
          <nav className="primary-nav" aria-label="主要导航">
            {items.map((item) => (
              <NavNode
                key={item.key}
                item={item}
                activeKey={activeKey}
                depth={0}
                onNavigate={navigate}
              />
            ))}
          </nav>
          <div className="sidebar-foot">
            <div className="user-card">
              <div className="avatar" aria-hidden>
                {initial}
              </div>
              <div>
                <strong>{displayName}</strong>
                <small>已登录</small>
              </div>
            </div>
          </div>
        </aside>
        {mobileOpen && (
          <button
            className="backdrop"
            type="button"
            aria-label="关闭导航"
            onClick={() => setMobileOpen(false)}
          />
        )}
        <main className="main-area erp-main">
          <header className="topbar erp-topbar">
            <button
              className="icon-button mobile-menu erp-mobile-menu"
              type="button"
              aria-label="打开导航"
              onClick={() => setMobileOpen(true)}
            >
              <MenuIcon />
            </button>
            <div className="breadcrumbs erp-breadcrumbs" aria-label="当前位置">
              <span>{title}</span>
              {currentLabel && (
                <>
                  <i>/</i>
                  <strong>{currentLabel}</strong>
                </>
              )}
            </div>
            <div className="top-actions">
              <div className="top-avatar" aria-hidden>
                {initial}
              </div>
              <span className="erp-user-name">{displayName}</span>
              <button
                className="top-logout"
                type="button"
                onClick={onLogout}
                disabled={logoutLoading}
                aria-busy={logoutLoading || undefined}
              >
                退出登录
              </button>
            </div>
          </header>
          <div id="main-content" tabIndex={-1} className="content-wrap erp-content">
            {children}
          </div>
        </main>
      </div>
    </>
  );
}

function NavNode({
  item,
  activeKey,
  depth,
  onNavigate,
}: {
  item: NavigationItem;
  activeKey: string;
  depth: number;
  onNavigate: (key: string) => void;
}) {
  const activeHere = branchHasActive(item, activeKey);
  const [open, setOpen] = useState(
    item.key === "project" || item.key === "project-management" || activeHere,
  );
  useEffect(() => {
    if (activeHere) setOpen(true);
  }, [activeHere]);

  if (!item.children?.length) {
    const current = activeKey === item.key;
    return (
      <button
        className={`nav-item ${current ? "active" : ""}`}
        type="button"
        aria-current={current ? "page" : undefined}
        onClick={() => onNavigate(item.key)}
      >
        <span>{item.label}</span>
      </button>
    );
  }

  if (depth === 0) {
    return (
      <div className={`nav-section ${open ? "is-open" : ""}`}>
        <button
          className="nav-section-toggle"
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
        >
          <span>{item.label}</span>
          <Chevron className="section-chevron" />
        </button>
        <div className={`nav-section-body ${open ? "is-open" : ""}`} hidden={!open}>
          <div className="nav-section-content">
            {item.children.map((child) => (
              <NavNode
                key={child.key}
                item={child}
                activeKey={activeKey}
                depth={depth + 1}
                onNavigate={onNavigate}
              />
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <>
      <button
        className={`nav-item nav-group ${open ? "is-open" : ""}`}
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span>{item.label}</span>
        <Chevron className="nav-chevron" />
      </button>
      <div className={`subnav ${open ? "is-open" : ""}`} hidden={!open}>
        {item.children.map((child) => (
          <button
            key={child.key}
            className={activeKey === child.key ? "active" : ""}
            type="button"
            aria-current={activeKey === child.key ? "page" : undefined}
            onClick={() => onNavigate(child.key)}
          >
            {child.label}
          </button>
        ))}
      </div>
    </>
  );
}

function branchHasActive(item: NavigationItem, activeKey: string): boolean {
  if (item.key === activeKey) return true;
  return item.children?.some((child) => branchHasActive(child, activeKey)) ?? false;
}

function Chevron({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden
    >
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

function MenuIcon() {
  return (
    <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}
