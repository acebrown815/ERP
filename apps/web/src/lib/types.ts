// Friendly aliases over the generated OpenAPI types (`npm run gen:api` regenerates src/types/api.ts).
import type { components } from "@/types/api";

type S = components["schemas"];

export type Me = S["MeOut"];
export type User = S["UserOut"];
export type RoleRef = S["RoleRef"];
export type Role = S["RoleOut"];
export type Permission = S["PermissionOut"];
export type Company = S["CompanyOut"];
export type Currency = S["CurrencyOut"];
export type ExchangeRate = S["RateOut"];
export type Category = S["CategoryOut"];
export type CategoryGroup = S["GroupOut"];
export type AuditEntry = S["AuditLogOut"];

export type Account = S["AccountOut"];
export type Period = S["PeriodOut"];
export type JournalEntry = S["JournalOut"];
export type TrialBalance = S["TrialBalanceOut"];
export type ProfitLoss = S["ProfitLossOut"];
export type BalanceSheet = S["BalanceSheetOut"];
export type StatementRow = S["StatementRow"];
export type Ledger = S["LedgerOut"];

export type Party = S["PartyOut"];
export type Organization = S["OrganizationOut"];
export type Employee = S["EmployeeOut"];
export type HireOption = S["HireOptionOut"];
export type HiredManagers = S["HiredManagersOut"];
export type HiredManagerRow = S["HiredManagerRow"];
export type EmployeeDetail = S["EmployeeDetailOut"];
export type Department = S["DepartmentOut"];
export type Project = S["ProjectOut"];

export type PaymentAccount = S["PaymentAccountOut"];
export type PaymentEntry = S["EntryOut"];
export type PaymentPreview = S["PaymentPreviewOut"];
export type Allocation = S["AllocationOut"];
export type SplitRow = S["SplitRow-Input"];

export type Page<T> = { items: T[]; total: number; page: number; page_size: number };

export type FormulaDefinition = S["FormulaDefinition"];
export type Formula = S["FormulaOut"];
export type FormulaDetail = S["FormulaDetailOut"];
export type FormulaVersion = S["FormulaVersionOut"];
export type FormulaPreview = S["FormulaPreviewOut"];
export type CompAssignment = S["AssignmentOut"];
export type SalaryPeriod = S["SalaryPeriodOut"];
export type SalaryBoard = S["BoardOut"];
export type SalaryBoardRow = S["BoardRow"];
export type SalaryComponent = S["SalaryComponent"];
export type SalaryAdjustment = S["AdjustmentOut"];
export type EmployeeSalary = S["EmployeeSalaryOut"];
export type EmployeeRevenue = S["EmployeeRevenueOut"];
export type SalaryCycle = S["CycleOut"];
export type RevenueReport = S["RevenueReportOut"];
export type Holdings = S["HoldingsOut"];
export type Milestone = S["MilestoneOut"];
export type Task = S["TaskOut"];
export type TaskDetail = S["TaskDetailOut"];
export type TimeEntry = S["TimeEntryOut"];
export type TaskComment = S["CommentOut"];
export type TaskProgress = S["ProgressOut"];
export type Timeline = S["TimelineOut"];
export type TimelineTask = S["TimelineTask"];
export type ProjectFinancials = S["ProjectFinancialsOut"];
export type CalendarEvent = S["EventOut"];
export type CalendarFeed = S["FeedOut"];
export type FeedItem = S["FeedItem"];
export type WorkloadRow = S["WorkloadRow"];
export type Notifications = S["NotificationsOut"];
export type CompanyDashboard = S["DashboardOut"];
export type Watchlist = S["WatchlistOut"];
export type Effectiveness = S["EffectivenessOut"];
export type WatchFlag = S["Flag"];
export type WatchHistory = S["HistoryOut"];
export type NotClient = S["NotClientOut"];
export type EmployeeAnalysis = S["EmployeeAnalysisOut"];
export type Brokers = S["BrokersOut"];
export type SystemChecks = S["ChecksOut"];
export type Backup = S["BackupOut"];
export type BackupJob = S["JobOut"];
export type Backups = S["BackupsOut"];
export type PartyReport = S["PartyReportOut"];
export type MonthlySummary = S["MonthlySummaryOut"];
export type CashFlow = S["CashFlowOut"];
export type CustomerAnalysis = S["CustomersOut"];
export type Trends = S["TrendsOut"];
export type TrendRow = S["TrendRow"];
export type Performance = S["PerformanceOut"];
export type ProjectTrend = S["ProjectTrendOut"];

// Weekly work reports
export type WeeklyMine = S["MyWeekOut"];
export type WeeklyReport = S["ReportOut"];
export type TaskPick = S["TaskPick"];
export type WeeklyPlan = S["PlanOut"];
export type WeeklyHistoryRow = S["HistoryRow"];
export type WeeklyTeam = S["TeamOut"];
export type WeeklyTeamRow = S["TeamRow"];
export type WeeklyDetail = S["DetailOut"];
export type WeeklyBrowse = S["BrowseOut"];
export type CompanyProgress = S["CompanyProgressOut"];
export type WeeklyTrend = S["TrendOut"];
export type MyPerformance = S["MyPerformanceOut"];

// Platform bids (Upwork, micro1, ...)
export type BidPlatform = S["BidPlatformOut"];
export type PlatformBid = S["PlatformBidOut"];
export type PlatformBidOptions = S["PlatformBidOptionsOut"];
export type PlatformBidStats = S["PlatformBidStatsOut"];
export type PlatformBidGroup = S["PlatformBidGroupOut"];
export type PlatformBidImport = S["PlatformBidImportOut"];
export type BidSheetTab = S["SheetTabOut"];

// Settings → AI
export type AiSettings = S["AiSettingsOut"];
export type AiTest = S["AiTestOut"];
export type NotificationSender = S["NotificationSenderOut"];
export type NotificationSenderTest = S["NotificationSenderTestOut"];
export type EmailPrefs = S["EmailPrefsOut"];
export type WeeklyInsightState = S["InsightState"];
export type GithubToken = S["TokenOut"];
export type SharedGithubToken = S["SharedTokenOut"];
export type DevSearchRun = S["RunOut"];
export type DevDuplicateCheck = S["DuplicateCheckOut"];
export type DevSearchEstimate = S["EstimateOut"];
export type DevSearchLogEntry = S["RunLogEntryOut"];
export type JobScrapeOverview = S["JobScrapeOverviewOut"];
export type JobScrapeRun = S["JobScrapeRunOut"];
export type JobScrapeRunDetail = S["JobScrapeRunDetailOut"];
export type JobScrapeLogEntry = S["JobScrapeLogEntryOut"];
export type JobScrapeSettings = S["JobScrapeSettingsOut"];
export type DevSearchesToday = S["SearchesTodayOut"];
export type GithubSettings = S["GithubSettingsOut"];
export type DevCandidate = S["CandidateOut"];
export type DevFinder = S["FinderOut"];
export type DevEmailSources = S["EmailSourcesOut"];
export type DevImport = S["DevImportOut"];
export type DevImportSource = S["DevImportIn"]["source"];
export type DevFacets = S["FacetsOut"];
export type DevMark = S["MarkOut"];
export type DevMarkStatus = S["MarkOut"]["status"];
export type DevStatusCounts = S["StatusCountsOut"];
export type SheetWebhook = S["WebhookOut"];
export type SheetExport = S["ExportOut"];
export type DevExportedTo = S["ExportedToOut"];
export type GithubProxy = S["ProxyOut"];
export type GithubProxies = S["ProxiesOut"];
export type ContactOutState = S["ContactOutStateOut"];
export type ContactOutCount = S["ContactOutCountOut"];
export type ContactOutPage = S["ContactOutPageOut"];
export type ContactOutPerson = S["ContactOutPersonOut"];
export type ContactOutReveal = S["RevealOut"];

// Mail
export type Mailbox = S["MailboxOut"];
export type MailAccount = S["MailAccountOut"];
export type MailFolder = S["MailFolderOut"];
export type MailRow = S["MailMessageRow"];
export type MailMessage = S["MailMessageOut"];
export type MailAddress = S["MailAddressOut"];
export type MailAttachment = S["MailAttachmentOut"];
export type MailDraft = S["MailDraftOut"];
export type MailBulk = S["MailBulkOut"];
