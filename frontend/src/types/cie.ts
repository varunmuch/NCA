export type StudentProfile = {
  name: string;
  email?: string | null;
  preferred_name: string;
  grade_level: string;
  school: string;
  country: string;
  favorite_subjects: string[];
  interests: string[];
  hobbies: string[];
  skills: string[];
  strengths: string[];
  activities: string[];
  career_aspiration: string;
  career_status: "" | "have_goal" | "exploring";
  academic_goals: string;
  learning_style: string;
  current_education: string;
  additional_context?: string | null;
  onboarding_completed: boolean;
  track?: TrackId | null;
};

export type TrackId = "computer-science-ai" | "engineering" | "biomedical";

export type TrackCitation = { source: string; url: string; as_of: string };

export type TrackNote = {
  id: string;
  text: string;
  applies_to: "math_spanish" | "year4_science" | "";
  citation?: TrackCitation;
};

export type TrackYear = { n: number; of: 4; pathway_course: string };

export type TrackSheet = {
  track: TrackId;
  name: string;
  years: { year: number; grade: string; classes: { row: string; course: string; citation?: TrackCitation }[] }[];
};

// What the screens need about the student's NeoCity track. When tracks are not
// approved yet it is just { approved: false } and no track UI shows.
export type TrackInfo = {
  approved: boolean;
  track?: TrackId | null;
  name?: string;
  needs_track?: boolean;
  options?: { id: TrackId; name: string }[];
  track_year?: TrackYear | null;
  sheet_notes?: TrackNote[];
  citation?: TrackCitation;
  classes?: { year: number; grade: string; row: string; course: string; citation?: TrackCitation }[];
  sheets?: TrackSheet[];
};

export type TrackChange = {
  ok: boolean;
  summary: string;
  data: { track: TrackId | null; name: string };
  undo_token?: string;
};

export type MeResponse = {
  display_name: string;
  track_info?: TrackInfo;
  profile: StudentProfile;
  account: { has_password: boolean; email_verified: boolean };
  is_staff: boolean;
};

export type FactStatus = "confirmed" | "suggested" | "dismissed";

export type StudentFact = {
  id: number;
  category: string;
  category_label: string;
  value: string;
  status: FactStatus;
  source_type: "student" | "conversation" | "document";
  source_id: string | null;
  source_excerpt: string;
  created_at: string | null;
  updated_at: string | null;
};

export type CareerSuggestion = {
  slug: string;
  title: string;
  family: string;
  family_label: string;
  why: string;
};

export type CounselorAction =
  | "build_plan"
  | "explore_careers"
  | "upload_document"
  | "update_profile"
  | "skill_check"
  | "project_ideas"
  | "certificates"
  | "interview_practice"
  | "career_roadmap";

export type ModuleType =
  | "skill_check"
  | "project_ideas"
  | "certificates"
  | "interview_practice"
  | "career_roadmap";

export type RecordsInvite = { missing: ("transcript" | "resume")[]; href?: string };

export type MessageMetadata = {
  care_help?: boolean;
  records_invite?: RecordsInvite;
  confirm_card?: ConfirmCard;
  chosen?: boolean;
  follow_up_question?: string;
  quick_replies?: string[];
  stuck?: boolean;
  glossary?: { term: string; definition: string; source: string; url: string }[];
  career_suggestions?: CareerSuggestion[];
  suggested_actions?: CounselorAction[];
  proposed_facts?: StudentFact[];
  module?: { type: ModuleType; result: Record<string, unknown> };
  action?: CounselorAction;
  error?: boolean;
  // Catalog pages the reply's facts come from.
  sources?: { id: string; title: string; url: string; fetched_at?: string; as_of?: string }[];
  // Figures or names removed because no source supported them.
  grounding?: { removed: { kind: string; text: string }[] };
  // The career page the counselor opened for a career the student named.
  open_career?: { slug: string; title: string; created?: boolean; note?: string; draft?: boolean; href?: string };
  // Record fields the counselor updated from what the student said.
  record_updates?: RecordUpdate[];
  // Things the counselor did or started for the student this turn.
  agent_actions?: AgentAction[];
  // Information the counselor asked for, with a form or links.
  info_request?: InfoRequest;
  // Colleges shown right in the chat for a college question.
  colleges?: CollegeCard[];
  // A page the student asked the counselor to open.
  navigate?: string;
  // A My Path change the counselor recommended; one tap makes it.
  proposed_change?: string;
  // Set only in the browser while a reply is still arriving.
  streaming?: boolean;
};

export type InfoRequest = {
  keys: string[];
  question: string;
  fields: { id: "sat" | "act" | "service_hours"; label: string; placeholder: string }[];
  links: { label: string; href: string }[];
};

export type PlanClarify = { clarify: { question: string; options: string[] } };

/** A distress or crisis message: the server answers with care text and changes nothing. */
export type PlanCare = { care: { reply: string } };

export type AgentAction = { kind: string; text: string; href?: string; running?: boolean };

export type AgentActivityItem = {
  id: number;
  kind: string;
  status: "running" | "done" | "failed";
  title: string;
  reason: string;
  detail: string;
  href: string;
  created_at: string | null;
  finished_at: string | null;
};

export type RecordUpdate = {
  field: "service_hours" | "paid_hours" | "sat" | "act" | "intended_major";
  label: string;
  old: number | string | null;
  new: number | string;
};

export type ChatMessage = {
  id: number | null;
  role: "user" | "assistant";
  content: string;
  metadata: MessageMetadata;
  created_at: string | null;
};

export type ConversationSummary = {
  id: string;
  title: string;
  is_legacy: boolean;
  created_at: string | null;
  updated_at: string | null;
  preview: string;
};

export type ConversationDetail = ConversationSummary & {
  messages: ChatMessage[];
};

export type CounselorTurnResponse = {
  conversation_id: string;
  conversation_title?: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  error?: string;
};

// Server-sent events from POST /me/counselor/messages/stream.
export type ProgressStep = "profile" | "memory" | "scholarships" | "career_page" | "writing";

export type ConfirmCard = {
  kind: "goal" | "next_step";
  slug?: string;
  title: string;
  previous?: string;
};

export type CounselorStreamEvent =
  | { event: "start"; conversation_id: string; user_message: ChatMessage }
  | { event: "progress"; step: ProgressStep }
  | { event: "delta"; text: string }
  | ({ event: "done" } & CounselorTurnResponse)
  | ({ event: "error" } & CounselorTurnResponse & { error: string });

export type CareerSummary = {
  slug: string;
  // Absent means official; a web-sourced draft is "draft".
  status?: "official" | "draft";
  title: string;
  family: string;
  family_label: string;
  description: string;
  subjects: string[];
  interests: string[];
  interest_labels: string[];
  job_zone: number | null;
  // Sourced numbers from the catalog; null when we don't have them.
  median_pay_us?: number | null;
  median_pay_fl?: number | null;
  pay_p10_us?: number | null;
  pay_p90_us?: number | null;
  pay_p10_fl?: number | null;
  pay_p90_fl?: number | null;
  growth_pct?: number | null;
  education?: string | null;
  source?: string | null;
  as_of?: string | null;
  saved?: boolean;
  match_reasons?: string[];
  match_score?: number;
  match_parts?: Partial<Record<"interests" | "setting" | "subjects" | "training", number>>;
  match_hint?: { field: string; text: string } | null;
  reason?: string;
  fit?: CareerFit;
};

export type CatalogSource = {
  name: string;
  publisher: string;
  license: string;
  license_url: string;
  url: string;
  modifications: string;
};

export type CareerDetail = CareerSummary & {
  onet_code: string;
  tasks: string[];
  knowledge: string[];
  skills: string[];
  preparation: string;
  education_summary: string;
  common_education: { level: string; percent: number }[];
  sample_titles: string[];
  related: string[];
  related_careers: CareerSummary[];
  source_url: string;
  source: CatalogSource;
  facts: CareerFacts | null;
  // A page for an official job title within another occupation ("AI Engineer").
  variant_of?: string;
  official_note?: string;
};

export type WageFigures = {
  annual_median?: number | null;
  annual_p10?: number | null;
  annual_p90?: number | null;
  hourly_median?: number | null;
  at_least?: string[];
};

export type DataSource = { name: string; url: string; period?: string; retrieved: string; all_jobs_growth_percent?: number };

export type CareerFacts = {
  soc: string;
  wages: { national: WageFigures | null; florida: WageFigures | null };
  outlook: { growth_percent: number | null; openings_per_year: number | null; period: string } | null;
  education: { typical_entry: string | null; work_experience: string | null; training: string | null } | null;
  ap_courses: string[];
  learning: { title: string; provider: string; url: string; cost: string }[];
  licenses: { title: string; agency: string; url: string; exam: string; education: string }[];
  retrieved: string;
  sources: {
    wages: DataSource;
    outlook: DataSource;
    education: DataSource;
    ap_courses: DataSource;
    licenses?: DataSource & { state: string };
    learning: DataSource & { reviewed?: boolean };
  };
};

export type CareersMeta = {
  families: { key: string; label: string }[];
  subjects: string[];
  interests: { key: string; label: string }[];
  source: CatalogSource;
  count: number;
};

export type CareerInsights = {
  day_to_day: string;
  connection_to_you: string;
  beginner_experiences: string[];
  alternative_routes: string[];
  questions_to_consider: string[];
};

export type CareerResource = {
  id: string;
  section: "learn" | "programs" | "scholarships" | "college";
  section_label: string;
  title: string;
  url: string;
  description: string;
  tags: string[];
};

export type RoadmapRung = { horizon: string; goal: string; steps: string[] };

export type CareerRoadmapContent = {
  headline: string;
  where_you_are: string;
  first_step: string;
  ladder: RoadmapRung[];
  what_to_learn: { topic: string; why: string; how: string }[];
  high_school_courses: { course: string; kind: string; why: string }[];
  college_majors: { major: string; why: string }[];
  certifications: { name: string; why: string; organization?: string; url?: string; beginner_friendly?: boolean }[];
  online_learning: { topic: string; provider: string; search: string; why: string; url: string }[];
  college_options: { name: string; kind: string; why: string; city?: string; url?: string; net_price?: number | null; graduation_rate?: number | null }[];
  picked_resources: { id: string; why: string }[];
};

export type CareerRoadmap = {
  slug: string;
  title: string;
  resources: CareerResource[];
  roadmap: CareerRoadmapContent | null;
  generated_at: string | null;
  timeline_id: number | null;
  path?: RoadmapHorizon[];
  you_are_here?: string | null;
  updates?: RoadmapUpdate[];
  cost_notes?: string[];
};

export type DocumentStatus = "processing" | "processed" | "failed";

export type StudentDocument = {
  id: number;
  doc_type: "resume" | "transcript";
  original_filename: string;
  content_type: string | null;
  size_bytes: number;
  status: DocumentStatus;
  extraction_method: string;
  error_message: string;
  uploaded_at: string | null;
  needs_processing: boolean;
  needs_details: boolean;
};

export type DocumentDetail = StudentDocument & {
  extraction: Record<string, unknown> | null;
  text_preview: string;
  facts: StudentFact[];
};

export type PlanMilestone = {
  id: string;
  title: string;
  description: string;
  timeframe: string;
  task_id?: number;
};

export type PlanRevision = {
  request: string;
  by?: "student" | "agent";
  summary: string;
  applied: string[];
  changes: { part: string; added: string[]; removed: string[] }[];
  record_updates: RecordUpdate[];
  actions: string[];
  previous_version: number;
};

export type PlanContent = {
  // How this version differs from the one it was revised from.
  revision?: PlanRevision;
  title: string;
  career_goal: string;
  career_direction: string;
  interests_and_strengths: string[];
  careers_exploring: { slug: string; title: string; why: string }[];
  academic_subjects: { subject: string; why: string }[];
  skills_to_develop: { skill: string; how: string }[];
  projects_and_activities: { title: string; description: string }[];
  learning_opportunities: { title: string; description: string }[];
  high_school_roadmap: { period: string; focus: string; steps: string[] }[];
  education_pathways: { path: string; description: string }[];
  short_term_milestones: PlanMilestone[];
  long_term_goals: string[];
  alternative_pathways: { title: string; description: string }[];
  next_three_actions: string[];
  next_action_task_ids?: number[];
  based_on: string;
  // Plans written since Phase 5 have schema 2 and the fields below.
  schema?: number;
  summary?: string;
  next_steps?: PlanStep[];
  careers?: PlanCareer[];
  this_year?: { period: string; steps: PlanYearStep[] }[];
  high_school?: { grade: string; focus: string }[];
  after_high_school?: { route: string; description: string }[];
  skills?: { skill: string; how: string }[];
  stage?: { grade: number; name: string; goal: string; priorities: string[] } | null;
  grounding?: { removed: { kind: string; text: string }[] };
  pathway?: Pathway;
};

export type PlanResource = { id: string; title: string; url: string; description: string; kind: string };

export type PlanStep = { title: string; why: string; how?: string; resource?: PlanResource | null; past?: boolean };

// Older plans have text steps; newer ones say how, with a real opportunity.
export type PlanYearStep = string | { text: string; how?: string; resource?: PlanResource | null; past?: boolean };

// A plan career: why from the plan, pay and education from BLS data.
export type PlanCareer = {
  slug: string;
  title: string;
  family_label: string;
  why: string;
  pay_median: number | null;
  pay_median_florida: number | null;
  pay_hourly: number | null;
  education: string | null;
  growth_percent: number | null;
  pay_source: string | null;
  outlook_source: string | null;
  as_of: string | null;
  education_survey?: EducationSurvey | null;
};

// What workers in an occupation say the job requires (O*NET survey).
export type EducationSurvey = {
  levels: { level: string; percent: number }[];
  respondents: number;
  small_sample: boolean;
  source: string;
};

export type PathwayCollege = {
  id: string;
  name: string;
  city: string;
  ownership: string;
  kind: "4-year" | "2-year";
  url: string;
  net_price: number | null;
  graduation_rate: number | null;
  central_florida: boolean;
  programs: { title: string; credential: string; earnings_median: number | null; earnings_years: string; cip4: string }[];
  why: string;
  // Added from the student's record when the plan is built.
  fit?: CollegeFit;
  admissions?: CollegeCard["admissions"];
  scholarships?: CollegeScholarships | null;
};

export type PathwayCertification = {
  id: string;
  name: string;
  organization: string;
  url: string;
  description: string;
  beginner_friendly: boolean;
  exam_required: boolean;
  why: string;
};

// Courses, majors, colleges and certifications for the plan's main career.
// The model picks from official lists; details come from the data.
export type Pathway = {
  career_slug: string;
  career_title: string;
  summary: string;
  courses: { course: string; grade: string; kind: string; why: string; description?: string; certifications?: string[]; citation?: TrackCitation }[];
  majors: { cip: string; title: string; includes?: string[]; florida_colleges: number; why: string }[];
  colleges: PathwayCollege[];
  certifications: PathwayCertification[];
  education_survey: EducationSurvey | null;
  sources: Record<string, { name?: string; url?: string; retrieved?: string }>;
  major_minor?: { major: FieldRef; minor: FieldRef; why_major: string; why_minor: string };
  bright_futures?: BrightFutures | null;
  // Present when NeoCity tracks are approved.
  track?: TrackId | null;
  track_year?: TrackYear | null;
  sheet_notes?: TrackNote[];
  citation?: TrackCitation;
  sheets?: TrackSheet[];
};

export type PlanSummary = {
  id: string;
  lineage_id: string;
  version: number;
  title: string;
  career_goal: string;
  status: "draft" | "saved";
  revision_note: string;
  created_at: string | null;
  updated_at: string | null;
};

export type PlanDetail = PlanSummary & {
  // Optional until the backend sends them (guided-flow).
  records_invite?: { show: boolean; missing: ("transcript" | "resume")[] };
  week_step?: NextStep | null;
  track?: TrackInfo;
  content: PlanContent;
  versions: PlanSummary[];
  task_status: Record<string, ProgressStatus>;
  timeline_id: number | null;
};

export type ProgressStatus = "not_started" | "in_progress" | "blocked" | "done";

export type ProgressTask = {
  id: number;
  timeline_id: number;
  title: string;
  notes: string;
  status: ProgressStatus;
  priority: string;
  due_date?: string | null;
  sort_order: number;
  created_at?: string | null;
  updated_at?: string | null;
};

export type ProgressTimeline = {
  id: number;
  title: string;
  description: string;
  start_date?: string | null;
  end_date?: string | null;
  status: ProgressStatus;
  sort_order: number;
  plan_id: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  tasks: ProgressTask[];
};

export type SourceRef = { name: string; url: string; as_of: string };

export type NextStep = {
  id: string;
  kind: string;
  title: string;
  why: string;
  how: string[];
  minutes: number;
  done_when: string;
  href: string;
  cta: string;
  due_date: string | null;
  source: SourceRef | null;
  description: string;
};

export type NextStepResponse = { primary: NextStep | null; alternatives: NextStep[]; track?: TrackInfo };

export type FitReason = { text: string; source: string; evidence: string; kind: string };

export type CareerFit = {
  reasons: FitReason[];
  check_this: string;
  little_to_go_on: boolean;
  message: string;
  suggest: string;
};

export type SavedNextAction = {
  kind: string;
  title: string;
  why: string;
  link: string;
  source: string | null;
  minutes: number;
};

export type GlossaryTerm = { term: string; definition: string; source: string; url: string; aliases?: string[] };

export type CostFigure = {
  kind: string;
  estimate: number | null;
  low: number | null;
  high: number | null;
  source: string;
  url: string;
  as_of: string;
  note: string;
  missing: boolean;
  calculator_url: string | null;
};

export type CollegeCostCompare = {
  id: string;
  name: string;
  yearly_cost: CostFigure;
  scholarships: {
    may_qualify: { name: string; for: string; wording: string }[];
    how: string;
    page: string;
    source: string;
    as_of: string;
    bright_futures: unknown;
    amounts: unknown;
    missing: boolean;
  };
  cost_after_scholarships: { estimate?: number | null; low?: number | null; high?: number | null; note?: string; missing?: boolean } | null;
  deadlines: { items: { title: string; date: string; source: string; url: string; as_of: string }[]; missing: boolean };
  what_would_change: string[] | string | null;
};

export type CostCompareResponse = { colleges: CollegeCostCompare[]; unknown_ids: string[]; max: number };

export type RoadmapDate = { title: string; date: string; source: string; url: string; as_of: string };

export type RoadmapStep = NextStep & { key: string; done: boolean; past?: boolean };

export type RoadmapHorizon = {
  key: string;
  horizon: string;
  goal: string;
  current: boolean;
  dates: RoadmapDate[];
  steps: RoadmapStep[];
};

export type RoadmapUpdate = { kind: string; id: string; title: string; what: string };

export type HomeDocument = {
  id: number;
  filename: string;
  status: DocumentStatus;
  uploaded_at: string | null;
};

export type HomeSummary = {
  name: string;
  grade_level: string;
  onboarding_completed: boolean;
  next_step: NextStep;
  next_step_alternatives?: NextStep[];
  latest_conversation: ConversationSummary | null;
  careers: CareerSummary[];
  documents: Record<"resume" | "transcript", HomeDocument | null>;
  plan: {
    id: string;
    title: string;
    status: "draft" | "saved";
    career_direction: string;
    next_three_actions: string[];
    updated_at: string | null;
  } | null;
  pending_facts: number;
  roadmaps: RoadmapSummary[];
  // The next open step from the saved plan, checkable from Home.
  this_week?: { id: number; title: string; due_date: string | null; status: string } | null;
  // What the student did since their previous visit (from their own records).
  since_last_time?: { since: string; items: string[] } | null;
  record?: HomeRecord;
  journey?: HomeJourney;
};

export type HomeJourney = {
  grade: string;
  major: string;
  college: { name: string; chance: number | null; label: string } | null;
  goal: string;
  plan_steps: number;
};

export type HomeRecord = {
  gpa_unweighted: number | null;
  gpa_weighted: number | null;
  advanced_courses: number;
  strong_areas: string[];
  tests: { sat: number | null; act: number | null };
  service_hours: number | null;
  riasec: string | null;
  major: string;
  minor: string;
  bright_futures: { summary: string; levels: { name: string; status: "on_track" | "not_yet" | "unknown" }[] };
  resume_done: number;
  resume_total: number;
  missing: { key: string; label: string; why: string }[];
};

export type RoadmapSummary = {
  slug: string;
  title: string;
  family: string;
  headline: string;
  first_step: string;
  tracked: boolean;
  updated_at: string | null;
};

export type EarlierAnswer = {
  id: number;
  section: string;
  prompt: string;
  response: Record<string, unknown>;
  created_at: string | null;
};

export type InterestQuizResult = {
  scores: Record<string, number>;
  code: string;
  top: { type: string; label: string; description: string; score: number }[];
  shape?: { key: string; title: string; body: string }[];
  preferences?: { settings: string[]; subjects: string[]; training: string };
  taken_at: string | null;
  careers: CareerSummary[];
  goal?: { slug: string; title: string } | null;
  other_careers?: CareerSummary[];
  // Major and minor sets from the agentic end of the quiz.
  majors?: MajorMinorResult | null;
};

export type CollegeFit = {
  label: "Reach" | "Match" | "Likely";
  // Estimated admission chance (%); null for open admission.
  chance: number | null;
  reason: string;
  explanation: string[];
  estimate: boolean;
  confidence: "high" | "medium" | "low";
};

export type CollegeScholarships = {
  page: string;
  how: string;
  awards: { name: string; for: string }[];
  retrieved: string;
};

export type CollegeCard = {
  id: string;
  name: string;
  city: string;
  ownership: string;
  kind: string;
  url: string;
  net_price: number | null;
  graduation_rate: number | null;
  students: number | null;
  admissions: {
    admit_rate?: number | null;
    sat_25?: number | null;
    sat_75?: number | null;
    act_25?: number | null;
    act_75?: number | null;
    test_policy?: string;
    price_calculator_url?: string;
  };
  programs: { title: string; credential: string; cip4?: string }[];
  fit: CollegeFit;
  scholarships: CollegeScholarships | null;
  why?: string;
};

export type BrightFutures = {
  name: string;
  url: string;
  source: string;
  common: string[];
  changes: string;
  summary: string;
  levels: {
    key: string;
    name: string;
    status: "on_track" | "not_yet" | "unknown";
    checks: { item: string; status: "met" | "not_yet" | "unknown"; note: string }[];
  }[];
};

export type FieldRef = { cip4: string; cip: string; title: string };

export type MajorMinorOption = {
  major: FieldRef;
  minor: FieldRef;
  why_major: string;
  why_minor: string;
  preferred?: boolean;
  interest_fit?: number;
  florida_colleges?: number;
  careers: { slug: string; title: string }[];
  colleges?: CollegeCard[];
};

export type MajorMinorResult = {
  generated_at: string;
  summary: string;
  options: MajorMinorOption[];
  based_on: { transcript: boolean; resume: boolean; quiz: boolean; tests: boolean; preference: string };
  bright_futures?: BrightFutures;
};

export type QuizField =
  | { id: string; kind: "text" | "number"; label: string; hint?: string; value?: string; optional: boolean }
  | { id: string; kind: "tests"; label: string; hint?: string; optional: boolean }
  | { id: string; kind: "choice"; label: string; options: string[]; optional: boolean };

export type QuizFollowUps = {
  fields: QuizField[];
  knows: { transcript: boolean; resume: boolean; gpa: number | null; service_hours: number | null; tests: { sat: number | null; act: number | null } };
};

export type AcademicAnswers = {
  intended_major?: string;
  sat?: number | string;
  act?: number | string;
  test_plan?: string;
  service_hours?: number | string;
  interests?: string;
  follow_ups?: Record<string, string>;
};

export type TranscriptCourse = { name: string; term: string; grade: string; points: number | null; level: string; area: string };

export type StudentRecord = {
  academics: {
    institution: string;
    grade_or_year: string;
    courses: TranscriptCourse[];
    in_progress: string[];
    gpa_unweighted: number | null;
    gpa_weighted: number | null;
    gpa_bright_futures: number | null;
    graded_courses: number;
    rigor: Record<string, number>;
    areas: { area: string; gpa: number; courses: number }[];
    strong_areas: string[];
    weak_areas: string[];
    trend: string;
  } | null;
  tests: { sat: number | null; act: number | null; plan: string };
  service_hours: number | null;
  service_hours_source: string;
  resume: Record<string, string[] | string | number | null> | null;
  resume_checklist: { key: string; label: string; hint: string; count: number; done: boolean }[];
  riasec: { code: string; top: string[]; labels: string[] } | null;
  intended_major: string;
  bright_futures: BrightFutures;
  missing: { key: string; label: string; why: string }[];
  major_minor: MajorMinorResult | null;
};

export type QuizChoice = { key: string; text: string };

export type InterestQuiz = {
  mode?: "general";
  // The student's career goal, when they have one (the focused quiz exists).
  goal?: string;
  activities: { items: { id: string; text: string }[]; scale: string[] };
  tradeoffs: { id: string; a: QuizChoice; b: QuizChoice }[];
  settings: { options: { key: string; label: string }[]; max: number };
  subjects: { options: string[]; max: number };
  training: { key: string; label: string; description: string }[];
  result: InterestQuizResult | null;
  // Pre-fills from the 2-minute quick quiz (the student can change every one).
  seed?: { activities: Record<string, number>; subjects: string[] } | null;
};

export type QuickQuestion = { id: string; prompt: string; options: { id: string; label: string }[] };

export type QuickResult = {
  matches: { slug: string; title: string; reasons: { text: string; signals: { kind: "quick_quiz" | "profile" | "fact"; label: string }[] }[]; bridge?: { note: string; source: string; url: string; as_of: string } }[];
  fewer_matches?: boolean;
  note: string;
  links: { slug: string; title: string; href: string }[];
  taken_at: string;
};

export type InterestQuizAnswers = {
  activities: Record<string, number>;
  tradeoffs: Record<string, "a" | "b">;
  settings: string[];
  subjects: string[];
  training: string;
};

export type StaffStudentRow = {
  id: string;
  name: string;
  email: string | null;
  grade_level: string;
  career_status: string;
  career_aspiration: string;
  top_interests: string[];
  last_active: string | null;
  active_this_week: boolean;
  messages: number;
  conversations: number;
  plan: "saved" | "draft" | "none";
  tasks_total: number;
  tasks_done: number;
  roadmaps: number;
  saved_careers: number;
  documents: number;
  flags: ("inactive" | "no_direction" | "plan_not_saved" | "document_failed")[];
};

export type StaffStudentDetail = {
  id: string;
  name: string;
  profile: Record<string, string | string[] | null>;
  quiz: InterestQuizResult | null;
  facts: { category: string; value: string }[];
  plan: (PlanSummary & { content: PlanContent }) | null;
  progress: ProgressTimeline[];
  roadmaps: RoadmapSummary[];
  saved_careers: CareerSummary[];
  documents: { id: number; filename: string; doc_type: string; status: string; uploaded_at: string | null }[];
};


// A career in 30 seconds, from official data only (no AI, instant).
export type QuickPathCollege = {
  name: string;
  city: string;
  kind: "4-year" | "2-year";
  ownership: string;
  url: string;
  net_price: number | null;
  graduation_rate: number | null;
  central_florida: boolean;
};

export type QuickPath = {
  slug: string;
  title: string;
  pay_median: number | null;
  pay_median_florida: number | null;
  education: string | null;
  education_survey: EducationSurvey | null;
  growth_percent: number | null;
  tasks: string[];
  courses: string[];
  university: QuickPathCollege | null;
  state_college: QuickPathCollege | null;
  certification: { name: string; organization: string; url: string; beginner_friendly: boolean } | null;
};

export type PlanStreamEvent =
  | { event: "progress"; text: string }
  | { event: "done"; plan: PlanDetail }
  | { event: "care"; reply: string }
  | { event: "error"; message: string };

// Suggestions from a transcript or resume, aimed at the student's goal.
export type DocumentReview =
  | { status: "not_ready" | "unsupported" | "needs_goal"; message: string }
  | {
      status: "ready";
      doc_type: "transcript" | "resume";
      goal_slug: string;
      goal_title: string;
      goal_source: "goal" | "quiz";
      summary: string;
      // Transcript
      done?: { course: string; matched: string }[];
      in_progress?: { course: string; matched: string }[];
      next_up?: string[];
      next_courses?: { course: string; kind: string; why: string }[];
      tips?: string[];
      // Resume
      strengths?: { skill: string; evidence: string }[];
      gaps?: string[];
      suggestions?: string[];
      certifications?: { name: string; organization: string; url: string; why: string }[];
    };

export type ServicePlace = {
  id: string;
  name: string;
  city: string;
  tags: string[];
  what: string;
  ages: string;
  url: string;
  on_district_list: boolean;
  fits: string;
};

export type ServiceLogEntry = { id: string; place: string; hours: number; date: string; note: string };

export type ServiceHours = {
  total: number;
  source: string;
  paid_hours: number | null;
  logged: number;
  log: ServiceLogEntry[];
  goals: { key: string; name: string; hours: number; left: number; met: boolean }[];
  district: { name: string; url: string; list_url: string; proposal_form_url: string; steps: string[]; tip: string };
  places: ServicePlace[];
  retrieved: string;
};

export type MemoryKind = "turn" | "summary" | "fact";

export type MemoryItem = {
  id: number;
  kind: MemoryKind;
  label: string;
  /** "superseded" means an older version, kept as history and never used. */
  status: "active" | "superseded";
  text: string;
  occurred_at: string;
  conversation_id: string | null;
  replaced_by: number | null;
  pinned: boolean;
};

export type MemoryList = {
  enabled: boolean;
  items: MemoryItem[];
  /** Pass as `before` to load the next page; null when there is no more. */
  next_before: string | null;
};

export type MemorySettings = {
  paused: boolean;
  retention_days: number | null;
  share_facts_with_staff: boolean;
};

/** A fact on a web-sourced draft page: the value and where it came from. */
export type CitedFact = { value: string; source: string; url: string; fetched_at: string };

/** A career page drafted from web sources; a counselor has not checked it yet. */
export type CareerDraft = {
  slug: string;
  title: string;
  status: "draft";
  source_kind: "web_draft";
  label: string;
  note: string;
  fields: {
    summary: CitedFact | null;
    tasks: CitedFact[];
    pay: CitedFact | null;
    growth: CitedFact | null;
    education: CitedFact | null;
  };
  sources: { title: string; url: string; fetched_at: string }[];
  missing: string[];
  missing_note: string;
};
