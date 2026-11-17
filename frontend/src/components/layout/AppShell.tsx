"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { signOut } from "next-auth/react";
import { ChevronUp, LogOut, Menu, MessageCircle, PanelLeftClose, PanelLeftOpen } from "lucide-react";

import { CounselorWidget } from "@/components/counselor/CounselorWidget";
import { Dialog } from "@/components/ui/Dialog";
import { ToastProvider } from "@/components/ui/Toast";
import { isActive, moreNav, primaryNav, type NavItem } from "@/lib/navigation";
import type { MeResponse } from "@/types/cie";

import { StudentProvider, initialsFor, useStudent } from "./StudentContext";
import { VerifyEmailBanner } from "./VerifyEmailBanner";

const COLLAPSE_KEY = "cie.sidebar.collapsed";
const COLLAPSE_EVENT = "cie:sidebar";

// The collapsed preference lives in localStorage (a per-browser
// convenience). Reading it through useSyncExternalStore keeps server and
// first client render identical (expanded) and avoids hydration warnings.
function subscribeCollapsed(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(COLLAPSE_EVENT, callback);

  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(COLLAPSE_EVENT, callback);
  };
}

function readCollapsed() {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeCollapsed(value: boolean) {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, value ? "1" : "0");
  } catch {
    // Storage can be unavailable (private mode); the toggle still works
    // for this page view via the event below.
  }

  window.dispatchEvent(new Event(COLLAPSE_EVENT));
}

export function BrandMark({ compact = false, dark = false }: { compact?: boolean; dark?: boolean }) {
  return (
    <Link href="/" className="flex items-center gap-2.5 rounded-xl">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/neocity-knight-mark.png"
        alt=""
        width={36}
        height={36}
        className={`size-9 shrink-0 object-contain ${dark ? "rounded-full bg-white p-0.5" : ""}`}
      />
      {!compact && (
        <span className="leading-tight">
          <span className={`block text-[11px] font-semibold ${dark ? "text-white/70" : "text-ink-muted"}`}>
            NeoCity Academy
          </span>
          <span className={`font-display block text-[17px] font-semibold ${dark ? "text-white" : "text-ink"}`}>Career Explorer</span>
        </span>
      )}
    </Link>
  );
}

function Avatar({ size = "md" }: { size?: "sm" | "md" }) {
  const { me, email } = useStudent();

  return (
    <span
      aria-hidden
      className={`flex shrink-0 items-center justify-center rounded-full bg-primary font-semibold text-white ${
        size === "sm" ? "size-8 text-xs" : "size-9 text-sm"
      }`}
    >
      {initialsFor(me.profile.preferred_name || me.profile.name || "", email)}
    </span>
  );
}

function SignOut({ compact = false, dark = false }: { compact?: boolean; dark?: boolean }) {
  const [busy, setBusy] = useState(false);

  return (
    <button
      type="button"
      disabled={busy}
      onClick={() => {
        setBusy(true);
        void signOut({ redirectTo: "/login" }).catch(() => setBusy(false));
      }}
      title={compact ? "Sign out" : undefined}
      className={`flex items-center gap-3 rounded-xl text-sm font-medium transition-colors disabled:opacity-60 ${
        dark ? "text-white/75 hover:bg-white/10 hover:text-white" : "text-danger hover:bg-danger-soft"
      } ${
        compact ? "size-11 justify-center" : "w-full px-3 py-2.5"
      }`}
    >
      <LogOut aria-hidden className="size-[18px]" />
      {!compact && (busy ? "Signing out…" : "Sign out")}
      {compact && <span className="sr-only">Sign out</span>}
    </button>
  );
}

// Chat is a tab on phones and an item in the desktop sidebar; it opens the same thread as the docked panel.
const CHAT_TAB: NavItem = { href: "/counselor", label: "Chat", icon: MessageCircle };

// One accent for every destination: soft when idle, solid when open.
const NAV_TILES: Record<string, { soft: string; solid: string; icon: string }> = {
  "/": { soft: "bg-primary-soft", solid: "bg-primary", icon: "text-primary" },
  "/explore": { soft: "bg-primary-soft", solid: "bg-primary", icon: "text-primary" },
  "/plan": { soft: "bg-primary-soft", solid: "bg-primary", icon: "text-primary" },
  "/profile": { soft: "bg-primary-soft", solid: "bg-primary", icon: "text-primary" },
  "/counselor": { soft: "bg-primary-soft", solid: "bg-primary", icon: "text-primary" },
};

const PLAIN_TILE = { soft: "bg-surface-2", solid: "bg-ink", icon: "text-ink-muted" };

function NavLink({
  item,
  pathname,
  compact,
  onNavigate,
}: {
  item: NavItem;
  pathname: string;
  compact: boolean;
  onNavigate?: () => void;
}) {
  const active = isActive(pathname, item.href);
  const Icon = item.icon;
  const tile = NAV_TILES[item.href] ?? PLAIN_TILE;

  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      title={compact ? item.label : undefined}
      className={`group relative flex items-center gap-3 rounded-2xl text-[15px] transition-[background-color,box-shadow,transform] ${
        compact ? "size-12 justify-center" : "px-2.5 py-2"
      } ${
        active
          ? "border-2 border-black/5 bg-white font-semibold text-ink shadow-[var(--shadow-raised)]"
          : "border-2 border-transparent font-medium text-ink-muted hover:bg-surface-2 hover:text-ink"
      }`}
    >
      <span
        aria-hidden
        className={`flex size-8 shrink-0 items-center justify-center rounded-xl border-2 border-black/5 transition-transform group-hover:-rotate-6 ${
          active ? `${tile.solid} ${tile.solid === "bg-sunny" ? "text-ink" : "text-white"}` : `${tile.soft} ${tile.icon}`
        }`}
      >
        <Icon className="size-4" />
      </span>
      {compact ? <span className="sr-only">{item.label}</span> : item.label}
    </Link>
  );
}

function AccountMenu({ collapsed }: { collapsed: boolean }) {
  const { me, email } = useStudent();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }

    const onDown = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };

    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);

    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="true"
        aria-label={collapsed ? "Account menu" : undefined}
        onClick={() => setOpen((value) => !value)}
        className={`flex items-center gap-3 rounded-xl text-left transition-colors hover:bg-surface-2 ${collapsed ? "size-11 justify-center" : "w-full px-3 py-2"}`}
      >
        <Avatar />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-semibold text-ink">{me.display_name || "Student"}</span>
              <span className="block truncate text-xs text-ink-muted">{email}</span>
            </span>
            <ChevronUp aria-hidden className={`size-4 text-ink-muted transition-transform ${open ? "" : "rotate-180"}`} />
          </>
        )}
      </button>
      {open && (
        <div className="absolute bottom-full left-0 z-50 mb-2 w-60 rounded-2xl border border-line bg-surface p-2 shadow-[var(--shadow-raised)]">
          <nav aria-label="Account" className="flex flex-col gap-1">
            {moreNav(Boolean(me.is_staff)).map((item) => (
              <NavLink key={item.href} item={item} pathname={pathname} compact={false} onNavigate={() => setOpen(false)} />
            ))}
          </nav>
          <div className="mt-1 border-t border-line pt-1">
            <SignOut />
          </div>
        </div>
      )}
    </div>
  );
}

function Sidebar({
  collapsed,
  onToggle,
  pathname,
}: {
  collapsed: boolean;
  onToggle: () => void;
  pathname: string;
}) {
  return (
    <aside
      className={`no-print fixed inset-y-0 left-0 z-40 hidden flex-col overflow-y-auto bg-white transition-[width] duration-200 lg:flex ${
        collapsed ? "w-[76px] items-center px-3" : "w-[264px] px-4"
      }`}
    >
      <div className={`flex h-[72px] shrink-0 items-center ${collapsed ? "justify-center" : "justify-between"}`}>
        <BrandMark compact={collapsed} />
      </div>

      <nav aria-label="Main" className="mt-2 flex flex-col gap-1">
        {[...primaryNav, CHAT_TAB].map((item) => (
          <NavLink key={item.href} item={item} pathname={pathname} compact={collapsed} />
        ))}
      </nav>

      <div className={`mt-auto flex flex-col gap-1 border-t-2 border-dashed border-line-strong py-3 ${collapsed ? "items-center" : ""}`}>
        <AccountMenu collapsed={collapsed} />
        <button
          type="button"
          onClick={onToggle}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className={`flex items-center gap-3 rounded-xl text-sm font-medium text-ink-muted transition-colors hover:bg-surface-2 hover:text-ink ${
            collapsed ? "size-11 justify-center" : "w-full px-3 py-2.5"
          }`}
        >
          {collapsed ? (
            <PanelLeftOpen aria-hidden className="size-[18px]" />
          ) : (
            <>
              <PanelLeftClose aria-hidden className="size-[18px]" />
              Collapse
            </>
          )}
        </button>
      </div>
    </aside>
  );
}

function MobileTopBar({ onMenu }: { onMenu: () => void }) {
  const { me, email } = useStudent();
  // The name must contain the visible initials (WCAG label in name).
  const initials = initialsFor(me.profile.preferred_name || me.profile.name || "", email);

  return (
    <header className="no-print sticky top-0 z-30 flex h-14 items-center justify-between border-b-2 border-black/5 bg-white px-4 lg:hidden">
      <BrandMark />
      <button
        type="button"
        onClick={onMenu}
        aria-label={`${initials}, open account menu`}
        className="flex items-center gap-1.5 rounded-full border-2 border-black/5 bg-white py-1 pl-1 pr-2.5 shadow-[var(--shadow-raised)]"
      >
        <Avatar size="sm" />
        <Menu aria-hidden className="size-4 text-ink" />
      </button>
    </header>
  );
}

function MobileTabBar({ pathname }: { pathname: string }) {
  return (
    <nav
      aria-label="Main"
      className="no-print fixed inset-x-0 bottom-0 z-40 border-t-2 border-black/5 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      <div className="mx-auto grid max-w-lg grid-cols-5">
        {[...primaryNav, CHAT_TAB].map((item) => {
          const active = isActive(pathname, item.href);
          const Icon = item.icon;

          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={`flex flex-col items-center gap-1 py-2.5 text-[11px] font-semibold transition-colors ${
                active ? "text-ink" : "text-ink-muted"
              }`}
            >
              <span
                className={`flex h-7 w-12 items-center justify-center rounded-full transition-colors ${
                  active ? "bg-primary-soft text-primary" : ""
                }`}
              >
                <Icon aria-hidden className="size-[19px]" />
              </span>
              {item.label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

function MobileMenu({
  open,
  onClose,
  pathname,
}: {
  open: boolean;
  onClose: () => void;
  pathname: string;
}) {
  const { me, email } = useStudent();

  return (
    <Dialog open={open} onClose={onClose} title="Account" side="left">
      <div className="flex items-center gap-3 rounded-2xl bg-surface-2 p-3">
        <Avatar />
        <div className="min-w-0">
          <p className="truncate font-semibold">{me.display_name || "Student"}</p>
          <p className="truncate text-sm text-ink-muted">{email}</p>
        </div>
      </div>
      <nav aria-label="Account" className="mt-4 flex flex-col gap-1">
        {moreNav(Boolean(me.is_staff)).map((item) => (
          <NavLink key={item.href} item={item} pathname={pathname} compact={false} onNavigate={onClose} />
        ))}
      </nav>
      <div className="mt-4 border-t border-line pt-4">
        <SignOut />
      </div>
    </Dialog>
  );
}

function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const collapsed = useSyncExternalStore(subscribeCollapsed, readCollapsed, () => false);
  const [menuOpen, setMenuOpen] = useState(false);

  // The counselor is a full-screen experience on phones.
  const immersive = pathname.startsWith("/counselor");

  function toggle() {
    writeCollapsed(!collapsed);
  }

  return (
    <div className="min-h-dvh">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[70] focus:rounded-full focus:bg-ink focus:px-4 focus:py-2 focus:text-canvas"
      >
        Skip to content
      </a>

      <Sidebar collapsed={collapsed} onToggle={toggle} pathname={pathname} />

      <div className={`transition-[padding] duration-200 ${collapsed ? "lg:pl-[76px]" : "lg:pl-[264px]"}`}>
        {!immersive && <MobileTopBar onMenu={() => setMenuOpen(true)} />}

        <main
          id="main"
          className={
            immersive
              ? ""
              : "mx-auto w-full max-w-[1200px] px-4 pb-[calc(6.5rem+env(safe-area-inset-bottom))] pt-6 sm:px-6 lg:px-10 lg:pb-24 lg:pt-10"
          }
        >
          {!immersive && <VerifyEmailBanner />}
          {children}
        </main>
      </div>

      {!immersive && <MobileTabBar pathname={pathname} />}
      {/* The counselor on every page, except its own. */}
      <CounselorWidget />
      <MobileMenu open={menuOpen} onClose={() => setMenuOpen(false)} pathname={pathname} />
    </div>
  );
}

export function AppShell({
  me,
  email,
  children,
}: {
  me: MeResponse;
  email: string;
  children: ReactNode;
}) {
  return (
    <StudentProvider initial={me} email={email}>
      <ToastProvider>
        <Shell>{children}</Shell>
      </ToastProvider>
    </StudentProvider>
  );
}
