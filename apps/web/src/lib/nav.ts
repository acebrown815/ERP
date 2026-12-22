import { hasGrant, type Scope } from "@/lib/grants";
import {
  Activity,
  ArrowLeftRight,
  Award,
  Banknote,
  BarChart3,
  BookOpenText,
  BookUser,
  Briefcase,
  Building2,
  CalendarClock,
  CalendarCheck,
  CalendarDays,
  CalendarRange,
  Calculator,
  ChartColumnBig,
  ChartGantt,
  ClipboardList,
  Coins,
  Contact,
  DatabaseBackup,
  Columns3,
  FileChartColumn,
  FileSpreadsheet,
  FolderKanban,
  Gauge,
  Gavel,
  UserRoundSearch,
  KeyRound,
  Handshake,
  HeartPulse,
  History,
  IdCard,
  Landmark,
  LayoutDashboard,
  Lightbulb,
  Network,
  Puzzle,
  Newspaper,
  Radar,
  ScanSearch,
  LineChart,
  MessageCircleQuestion,
  ListChecks,
  Mail,
  ListTree,
  MonitorSmartphone,
  NotebookPen,
  PieChart,
  Scale,
  Send,
  Sheet,
  Settings,
  ShieldCheck,
  Sparkles,
  BellRing,
  SquareFunction,
  Tags,
  Target,
  Timer,
  TrendingUp,
  Truck,
  Upload,
  UserCog,
  UserRoundCheck,
  Users,
  UsersRound,
  Wallet,
  type LucideIcon,
} from "lucide-react";

export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  /** Visible when the user holds any of these permissions. Empty = every signed-in user. */
  anyOf?: string[];
  /** Visible only with company-wide ("all") scope on this permission, e.g. team-level bidding reports. */
  allScope?: string;
  /** Phase in which the screen ships (docs/architecture.md, Section 18). Undefined = available now. */
  phase?: number;
  /** Not in a hired manager's menu, for pages open to every signed-in user that don't concern them. */
  hideForHire?: boolean;
  /** Not in an administrator's menu: their own pages (My Salary, My Bidding, My Performance), which an admin doesn't use. */
  hideForAdmin?: boolean;
  /** The label a hired manager sees, where the usual one would mislead. */
  hireLabel?: string;
  /** Screens shown as tabs under this one entry; it is highlighted on any of them. */
  tabs?: NavItem[];
};

/** Bidding → BidBot & Settings: the extension to download (every bidder), the bidding sheets, and the platforms bids
 * are made on (managers). */
export const BID_TABS: NavItem[] = [
  { label: "BidBot Extension", href: "/bidding/extension", icon: Puzzle, anyOf: ["bidding.read"] },
  { label: "Bidding Sheets", href: "/bidding/sheets", icon: Sheet, anyOf: ["bidding.manage"] },
  { label: "Platforms", href: "/bidding/platforms", icon: MonitorSmartphone, anyOf: ["platform_bids.manage"] },
];

/** Sourcing → Developers: the shared list of developers found, and searching GitHub or ContactOut for more. */
export const FIND_TABS: NavItem[] = [
  { label: "Developers", href: "/github/developers", icon: BookUser, anyOf: ["dev_search.use"] },
  { label: "GitHub search", href: "/github/searches", icon: UserRoundSearch, anyOf: ["dev_search.use"] },
  { label: "ContactOut search", href: "/github/contactout", icon: Contact, anyOf: ["dev_search.use"] },
];

/** Sourcing → Keys & Proxies: what searches use to reach GitHub and ContactOut. */
export const KEY_TABS: NavItem[] = [
  { label: "GitHub tokens", href: "/github/tokens", icon: KeyRound, anyOf: ["dev_search.use"] },
  { label: "ContactOut key", href: "/github/contactout-key", icon: Contact, anyOf: ["dev_search.use"] },
  { label: "Proxies", href: "/github/proxies", icon: Network, anyOf: ["dev_search.use"] },
];

/** Settings → Data & Backups: bringing existing data in, and keeping copies of it. */
export const DATA_TABS: NavItem[] = [
  { label: "Data Import", href: "/settings/imports", icon: Upload, anyOf: ["imports.manage"] },
  { label: "Backups", href: "/settings/backups", icon: DatabaseBackup, anyOf: ["backups.manage"] },
];

/** Settings → Finance Setup. The first is open to every staff member, so the entry's href always works. */
export const MONEY_TABS: NavItem[] = [
  { label: "Currencies & Rates", href: "/settings/currencies", icon: Coins },
  { label: "Payment Accounts", href: "/settings/payment-accounts", icon: Landmark, anyOf: ["payment_accounts.manage", "payments.create:all"] },
  { label: "Salary Cycle", href: "/settings/salary-cycle", icon: CalendarClock, anyOf: ["salary.read", "salary.configure_cycle"] },
  { label: "Accounting Periods", href: "/settings/periods", icon: CalendarRange, anyOf: ["periods.close", "reports.financial"] },
];

export type NavSection = {
  label: string;
  icon: LucideIcon;
  items: NavItem[];
  /** Items render as top-level links instead of a collapsible group. */
  flat?: boolean;
};

export const NAV: NavSection[] = [
  {
    label: "Home",
    icon: LayoutDashboard,
    flat: true,
    items: [
      { label: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
      { label: "Mail", href: "/mail", icon: Mail, hideForHire: true },
      { label: "My Salary", href: "/me", icon: Wallet, anyOf: ["salary.read"], hideForAdmin: true },
    ],
  },
  {
    label: "Accounting",
    icon: Calculator,
    items: [
      // Employees see the payments about themselves (read-only).
      { label: "Payment Entries", href: "/accounting/payment-entries", icon: ArrowLeftRight, hireLabel: "Payments", anyOf: ["payments.create", "reports.financial", "salary.read", "revenue.read", "payments.read_own"] },
      // Finance: every entry. Staff: the entries their own payments posted (a department manager: their group's too).
      { label: "Journal Entries", href: "/accounting/journal-entries", icon: NotebookPen, hideForHire: true, anyOf: ["journals.post", "reports.financial", "payments.create", "salary.read", "revenue.read", "payments.read_own"] },
      { label: "Chart of Accounts", href: "/accounting/chart-of-accounts", icon: ListTree, anyOf: ["accounts.read"] },
      { label: "General Ledger", href: "/accounting/general-ledger", icon: BookOpenText, hideForHire: true, anyOf: ["journals.post", "reports.financial", "payments.create", "salary.read", "revenue.read", "payments.read_own"] },
    ],
  },
  {
    label: "Bidding",
    icon: Gavel,
    items: [
      { label: "My Bidding", href: "/bidding/me", icon: Target, anyOf: ["bidding.read"], hideForAdmin: true },
      { label: "Team Overview", href: "/bidding", icon: Gauge, allScope: "bidding.read" },
      { label: "Daily Report", href: "/bidding/daily", icon: CalendarCheck, allScope: "bidding.read" },
      // Every platform: the bids sheet's job-board applications and the platform bids (platform_bids module).
      { label: "All Bids", href: "/bidding/bids", icon: Send, anyOf: ["platform_bids.read"] },
      { label: "Job List", href: "/bidding/jobs", icon: Newspaper, anyOf: ["bidding.read"] },
      // The job sites' boards, crawled by the ERP's own scraper (job_scrape module) into the job list and its sheet.
      { label: "Job Scraper", href: "/bidding/scraper", icon: ScanSearch, anyOf: ["bidding.manage"] },
      // One entry for the BidBot extension (every bidder downloads it) and the bid settings (managers); the screen shows
      // them as tabs (bidding/(setup)/layout.tsx), each to those who may open it.
      { label: "BidBot & Settings", href: "/bidding/extension", icon: Puzzle, anyOf: ["bidding.read", "bidding.manage", "platform_bids.manage"], tabs: BID_TABS },
    ],
  },
  {
    // Finding developers (dev_search module): GitHub searches run in the background worker; ContactOut on request.
    label: "Sourcing",
    icon: UserRoundSearch,
    items: [
      // One entry for the list and both searches; the screen shows them as tabs (github/(find)/layout.tsx).
      { label: "Developers", href: "/github/developers", icon: BookUser, anyOf: ["dev_search.use"], tabs: FIND_TABS },
      // One entry for the three; the screen shows them as tabs (github/(keys)/layout.tsx).
      { label: "Keys & Proxies", href: "/github/tokens", icon: KeyRound, anyOf: ["dev_search.use"], tabs: KEY_TABS },
      { label: "My Sheets", href: "/github/sheets", icon: FileSpreadsheet, anyOf: ["dev_search.use"] },
    ],
  },
  {
    label: "Parties",
    icon: Building2,
    items: [
      { label: "Customers", href: "/parties/customers", icon: Handshake, anyOf: ["parties.read"] },
      { label: "Suppliers", href: "/parties/suppliers", icon: Truck, anyOf: ["parties.read"] },
      { label: "Other Parties", href: "/parties/other", icon: Contact, anyOf: ["parties.read"] },
    ],
  },
  {
    label: "Employees",
    icon: Users,
    items: [
      { label: "Directory", href: "/employees", icon: IdCard, anyOf: ["employees.read"], hideForHire: true },
      { label: "Departments", href: "/employees/departments", icon: Network, anyOf: ["employees.read"], hideForHire: true },
      { label: "Hired Managers", href: "/employees/hired-managers", icon: UserRoundCheck, anyOf: ["hired_managers.read"] },
      { label: "Revenue Contributions", href: "/employees/revenue", icon: TrendingUp, anyOf: ["revenue.read"] },
      { label: "Salary", href: "/employees/salary", icon: Banknote, anyOf: ["salary.read"] },
      { label: "Salary Formulas", href: "/employees/salary-formulas", icon: SquareFunction, allScope: "comp_formulas.read" },
    ],
  },
  {
    label: "Projects",
    icon: Briefcase,
    items: [
      { label: "All Projects", href: "/projects", icon: FolderKanban, hireLabel: "My Projects", anyOf: ["projects.read"] },
      { label: "Tasks", href: "/projects/tasks", icon: ListChecks, anyOf: ["projects.read"] },
      { label: "Kanban Board", href: "/projects/board", icon: Columns3, anyOf: ["projects.read"] },
      { label: "Gantt Timeline", href: "/projects/timeline", icon: ChartGantt, anyOf: ["projects.read"] },
      { label: "Project Financials", href: "/projects/financials", icon: PieChart, anyOf: ["projects.read_financials"] },
    ],
  },
  {
    label: "Calendar",
    icon: CalendarDays,
    items: [
      { label: "My Calendar", href: "/calendar/me", icon: CalendarDays },
      { label: "Team Calendar", href: "/calendar/team", icon: UsersRound, hideForHire: true },
      { label: "Company Calendar", href: "/calendar/company", icon: Building2, hideForHire: true },
    ],
  },
  {
    // How people and work are going: the weekly reports, and the reports built on them or on each person's figures.
    label: "Performance",
    icon: Activity,
    items: [
      // Those whose role writes weekly reports (Project Manager by default), and reviewers. Its views (My report, My
      // team, Company) are tabs on the page, shown by what each person writes and reviews.
      { label: "Weekly Report", href: "/weekly-report", icon: ClipboardList, hideForHire: true, anyOf: ["work_reports.submit", "work_reports.review"] },
      // Their own report; finance has the Watchlist and each employee's Analysis instead.
      { label: "My Performance", href: "/reports/me", icon: Activity, anyOf: ["reports.my_performance"], hideForHire: true, hideForAdmin: true },
      // Everyone's figures side by side. Someone who sees only their own salary would see one row, which My
      // Performance shows better, so it isn't in their menu.
      { label: "Employee Performance", href: "/reports/employee-performance", icon: Award, anyOf: ["salary.read:department"] },
      // Time from weekly reports against each project's income (reporting/effectiveness.py). Finance: every project.
      // Employees (reports.my_performance): their own projects, their own time and the revenue credited to them.
      { label: "Project Effectiveness", href: "/reports/project-effectiveness", icon: Timer, anyOf: ["projects.read_financials:department", "reports.my_performance"], hideForHire: true },
      // Finance: the whole company. Others: what concerns them (reports.my_performance).
      { label: "Watchlist", href: "/reports/watchlist", icon: Radar, anyOf: ["reports.financial", "reports.my_performance"], hideForHire: true },
    ],
  },
  {
    label: "Finance Reports",
    icon: BarChart3,
    items: [
      { label: "Overview", href: "/reports/overview", icon: Lightbulb, anyOf: ["reports.financial", "salary.read:department"] },
      // One salary period of a department manager's group, to print or send (reporting/group_month.py): the manager's
      // own; finance picks any group.
      { label: "Group Month", href: "/reports/group-month", icon: CalendarRange, anyOf: ["reports.financial", "salary.read:department"] },
      // Overview also holds the weekly AI Company Brief (?view=brief). The cash forecast: reporting/forecast.py.
      { label: "Revenue Forecast", href: "/reports/forecast", icon: TrendingUp, anyOf: ["reports.financial"] },
      // Finance sees the company; anyone with salary.read sees their own months (or their teams').
      { label: "Monthly Summary", href: "/reports/monthly", icon: FileChartColumn, anyOf: ["reports.financial", "salary.read"] },
      // Finance: the whole company. Employees (reports.my_performance): their own share.
      { label: "Customer & Supplier Analysis", href: "/reports/parties", icon: ChartColumnBig, anyOf: ["reports.financial", "reports.my_performance"], hideForHire: true },
      { label: "Income & Expenses", href: "/reports/trends", icon: LineChart, anyOf: ["reports.financial", "reports.my_performance"], hideForHire: true },
      { label: "Financial Statements", href: "/accounting/statements", icon: Scale, anyOf: ["reports.financial"] },
      // Plain-language questions, answered by the AI from read-only lookups this person may make (reporting/ask.py):
      // the company's figures for finance and admins, an employee's own (My Performance) for everyone else, and how
      // to use the ERP for anyone. Also the chat bubble on every page (components/ai/ask-bubble.tsx).
      { label: "Ask the ERP", href: "/reports/ask", icon: MessageCircleQuestion, hideForHire: true },
    ],
  },
  {
    label: "Settings",
    icon: Settings,
    items: [
      { label: "Company", href: "/settings/company", icon: Building2, hideForHire: true },
      { label: "Users", href: "/settings/users", icon: UserCog, anyOf: ["users.manage"] },
      { label: "Roles & Permissions", href: "/settings/roles", icon: ShieldCheck, anyOf: ["roles.manage"] },
      { label: "Custom Categories", href: "/settings/categories", icon: Tags, hideForHire: true },
      // One entry for the three; the screen shows them as tabs (settings/(money)/layout.tsx).
      { label: "Finance Setup", href: "/settings/currencies", icon: Coins, hideForHire: true, tabs: MONEY_TABS },
      { label: "AI", href: "/settings/ai", icon: Sparkles, anyOf: ["settings.manage"] },
      { label: "Notifications", href: "/settings/notifications", icon: BellRing, anyOf: ["settings.manage"] },
      // One entry for both; the screen shows them as tabs (settings/(data)/layout.tsx).
      { label: "Data & Backups", href: "/settings/imports", icon: DatabaseBackup, anyOf: ["imports.manage", "backups.manage"], tabs: DATA_TABS },
      { label: "Audit Log", href: "/settings/audit-logs", icon: History, anyOf: ["audit.read"] },
      { label: "System Checks", href: "/settings/system", icon: HeartPulse, anyOf: ["audit.read:all"] },
    ],
  },
];

export function canSee(item: NavItem, permissions: Record<string, string>, isHire = false, isAdmin = false): boolean {
  if (isAdmin && item.hideForAdmin) return false;
  if (isHire && item.hideForHire) return false;
  if (item.allScope && permissions[item.allScope] !== "all") return false;
  // "payments.create:all" means granted for every record, not only one's own.
  return (
    !item.anyOf?.length ||
    item.anyOf.some((entry) => {
      const [p, scope] = entry.split(":");
      return hasGrant(permissions, p!, (scope as Scope | undefined) ?? "own");
    })
  );
}

const HIRE_SCREENS = ["/dashboard", "/projects", "/accounting/payment-entries", "/calendar/me"];
const NOT_FOR_HIRES = ["/projects/financials", "/accounting/payment-entries/new"];

/** The screens a hired manager can open. Anything else sends them to their dashboard; the API refuses it anyway. */
export function hireMayOpen(pathname: string): boolean {
  const within = (root: string) => pathname === root || pathname.startsWith(`${root}/`);
  return HIRE_SCREENS.some(within) && !NOT_FOR_HIRES.some(within);
}

export function findNavItem(pathname: string): NavItem | undefined {
  return NAV.flatMap((s) => s.items).find((i) => i.href === pathname);
}

/** The single item to highlight: the longest href that is the path or a parent of it (so /employees/salary doesn't also light up /employees). */
export function activeHref(pathname: string): string | undefined {
  let best: string | undefined;
  for (const i of NAV.flatMap((s) => s.items)) {
    if ((pathname === i.href || pathname.startsWith(`${i.href}/`)) && (!best || i.href.length > best.length)) best = i.href;
    if (i.tabs?.some((t) => pathname === t.href || pathname.startsWith(`${t.href}/`))) return i.href;
  }
  return best;
}
