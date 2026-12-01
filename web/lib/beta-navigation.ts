// Beta navigation contract.
//
// Plan access is a first-class destination. On phones the bottom bar is
// the primary navigation (Overview, Today, Plan, History, Timer), with + Create
// (the /create choice screen) and the account menu at the top instead of a
// sidebar. Camp Setup is an occasional task reached from Create, not a tab. Nutrition is
// a weight tracker reached from the side menu and Overview, not a tab. The Progress page is deliberately reached from the XP card on
// Overview for now, rather than being promoted into primary navigation.

export type NavItem = {
  href: string;
  label: string;
  meta?: string;
};

export const BOTTOM_NAV_ITEMS: readonly NavItem[] = [
  { href: "/", label: "Overview" },
  { href: "/today", label: "Today" },
  { href: "/plans", label: "Plan" },
  { href: "/history", label: "History" },
  { href: "/timer", label: "Timer" },
] as const;

export const SIDE_NAV_ITEMS: readonly NavItem[] = [
  { href: "/", label: "Overview", meta: "Camp status" },
  { href: "/today", label: "Today", meta: "Check-in and session log" },
  { href: "/plans", label: "Plan", meta: "Active and saved plans" },
  { href: "/history", label: "History", meta: "Sessions, check-ins, injuries" },
  { href: "/chat", label: "Coach chat", meta: "Messages with your coach" },
  { href: "/timer", label: "Round timer", meta: "Rounds and rest, any time" },
  { href: "/fight-iq", label: "Fight IQ", meta: "Read the fight, make the call" },
  { href: "/nutrition", label: "Weight tracker", meta: "Daily weights and trend to target" },
  { href: "/onboarding", label: "Camp Setup", meta: "Start or edit your camp" },
  { href: "/settings", label: "Settings", meta: "Account & preferences" },
] as const;

// `/private-trial` and `/consent` are one-way gates: every tab would only bounce
// the athlete straight back to the gate, so the bar is dead chrome there (and it
// sat on top of the gate's only action). The Menu keeps sign-out reachable.
const TAB_BAR_HIDDEN_ROUTES = new Set<string>([
  "/get-started",
  "/login",
  "/signup",
  "/forgot-password",
  "/reset-password",
  "/private-trial",
  "/consent",
]);

// Whether the phone bottom bar (and with it + Create and the account button
// in place of the sidebar) belongs on this route. Admin keeps its sidebar.
export function showsMobileTabBar(pathname: string, signedIn: boolean, coachWorkspace = false): boolean {
  const isAdminRoute = pathname === "/admin" || pathname.startsWith("/admin/");
  return signedIn && !isAdminRoute && (coachWorkspace || !pathname.startsWith("/coach")) && !TAB_BAR_HIDDEN_ROUTES.has(pathname);
}

export function isStandaloneNutritionPath(path: string): boolean {
  return /^\/nutrition(\/|\?|#|$)/.test(path);
}

export const COACH_NAV_ITEMS: readonly NavItem[] = [
  { href: "/coach", label: "Overview", meta: "Team activity and alerts" },
  { href: "/coach/chats", label: "Chats", meta: "Messages with your fighters" },
  { href: "/coach/fighters", label: "Fighters", meta: "Profiles and training progress" },
  { href: "/coach/plans", label: "Plans", meta: "Build plans and track assignments" },
  { href: "/coach/log", label: "Log Session", meta: "Record fighter training" },
  { href: "/coach/invitations", label: "Invitations", meta: "Invite and manage fighters" },
  { href: "/coach/settings", label: "Settings", meta: "Account and preferences" },
];

export function isCoachWorkspace(pathname: string, role?: string | null): boolean {
  return role === "coach" || ((role === "admin" || !role) && (pathname === "/coach" || pathname.startsWith("/coach/")));
}
