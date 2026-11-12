import {
  Compass,
  GraduationCap,
  House,
  LifeBuoy,
  Map,
  Settings,
  UserRound,
  type LucideIcon,
} from "lucide-react";

export type NavItem = {
  href: string;
  label: string;
  shortLabel?: string;
  icon: LucideIcon;
};

// Four destinations. Settings, Help and the staff dashboard live in the
// account menu; the counselor is the docked chat (and /counselor).
export const primaryNav: NavItem[] = [
  { href: "/", label: "Home", icon: House },
  { href: "/explore", label: "Explore", icon: Compass },
  { href: "/plan", label: "My Path", icon: Map },
  { href: "/profile", label: "Profile", icon: UserRound },
];

export const secondaryNav: NavItem[] = [
  { href: "/settings", label: "Settings", icon: Settings },
  { href: "/help", label: "Help", icon: LifeBuoy },
];

// Only shown to verified school counselors.
export const staffNav: NavItem = { href: "/staff", label: "Counselor Dashboard", icon: GraduationCap };

export function moreNav(isStaff: boolean): NavItem[] {
  return isStaff ? [staffNav, ...secondaryNav] : secondaryNav;
}

export function isActive(pathname: string, href: string) {
  if (href === "/") {
    return pathname === "/";
  }

  return pathname === href || pathname.startsWith(`${href}/`);
}
