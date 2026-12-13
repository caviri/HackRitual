/**
 * Thin wrapper around the FastAPI backend served by the same container.
 *
 * Two patterns:
 *
 *   • `fetchJson<T>(path, fallback)` — returns `fallback` if the request
 *     fails (network down, 4xx/5xx, JSON parse error). Used during the
 *     proposal phase when the backend may not be deployed alongside the
 *     static export.
 *
 *   • `requireJson<T>(path)` — throws on any failure. Use for forms.
 *
 * Endpoints map 1:1 to the FastAPI routers under /api/*.
 */

import type { ApplicationPreferences, ApplicationQuestion } from './application-form';

export type EventState = 'DRAFT' | 'OPEN' | 'FROZEN' | 'FINAL' | 'ARCHIVED';
export type ImageEffect = 'none' | 'dither' | 'halftone';
export type ProjectStatus = 'proposed' | 'approved' | 'rejected';
export type SubmissionStatus = 'draft' | 'final' | 'withdrawn';
export type EventAction = 'register' | 'teams' | 'propose' | 'submit';

export interface EventConfig {
  registration_open: boolean;
  event_capacity?: number;
  team_capacity?: number;
  action_phases?: Partial<Record<EventAction, string>>;
}

export interface ActionWindow {
  phase_id: string;
  starts_at: string | null;
  ends_at: string | null;
  extended_until?: string | null;
}

export interface EventDTO {
  id: string;
  title: string;
  type: string;
  state: EventState;
  start: string;
  end: string;
  config: EventConfig;
  auto_transitions?: boolean;
  actions?: Partial<Record<EventAction, boolean>>;
  action_windows?: Partial<Record<EventAction, ActionWindow>>;
}

export interface TrackDTO {
  id: string;
  event_id: string;
  name: string;
  description: string | null;
  created_at: string;
  modified_at: string;
}

export interface PhaseDTO {
  id: string;
  event_id: string;
  name: string;
  description: string | null;
  starts_at: string | null;
  ends_at: string | null;
  created_at: string;
  modified_at: string;
}

export interface PageDTO {
  id: string;
  slug: string;
  event_id: string;
  title: string;
  content: string;
  visible: boolean;
  order: number;
  phase_id: string | null;
  created_at: string;
  modified_at: string;
}

export interface ProjectDTO {
  id: string;
  event_id: string;
  track_id: string | null;
  proposed_by_participant_id: string;
  title: string;
  description: string;
  image: string | null;
  status: ProjectStatus;
  created_at: string;
  modified_at: string;
}

export interface SubmissionDTO {
  id: string;
  event_id: string;
  project_id: string;
  participant_id: string;
  version: number;
  title: string | null;
  description: string | null;
  result: string | null;
  payload_json: string | null;
  status: SubmissionStatus;
  created_at: string;
  modified_at: string;
}

export interface ParticipantDTO {
  image?: string | null;
  is_waiting?: boolean;
  id: string;
  event_id: string;
  type: 'human' | 'agent' | 'team';
  display_name: string;
  affiliation: string | null;
  links?: string[] | null;
  status: string;
  created_at?: string;
}

export interface ScoreDTO {
  id: string;
  submission_id: string;
  score_value: number;
  breakdown: Record<string, number>;
  notes: string | null;
  status: string;
  scorer_version: string | null;
  scored_at: string | null;
}

export interface LogEntryDTO {
  id: string;
  ts: string;
  actor: string | null;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  summary: string | null;
}

export interface LogPageDTO {
  entries: LogEntryDTO[];
  total: number;
  limit: number;
  offset: number;
}

export interface CommitDTO {
  sha: string;
  sha_short: string;
  branch: string | null;
  message: string;
  message_first_line: string;
  author_name: string;
  author_login: string | null;
  author_avatar_url: string | null;
  author_profile_url: string | null;
  committed_at: string;
}

export interface RepoDTO {
  id: string;
  project_id: string;
  url: string;
  host: string;
  owner: string;
  repo: string;
  label: string | null;
  default_branch: string | null;
  description: string | null;
  stars: number | null;
  last_pushed_at: string | null;
  last_polled_at: string | null;
  polling_error: string | null;
  commits: CommitDTO[];
}

export interface AgentDTO {
  id: string;
  name: string;
  owner_user_id: string | null;
  owner_email: string | null;
  status: string;
  created_at: string;
  key_preview: string;
}

export interface AgentCreatedDTO {
  agent: AgentDTO;
  participant_id: string | null;
  api_key: string;
}

export interface PortraitInfo {
  url: string | null;
  effect: ImageEffect | null;
  contrast: number | null;
  brightness: number | null;
  scale: number | null;
}

export interface MeParticipantDTO {
  id: string;
  display_name: string;
  type: 'human' | 'agent' | 'team';
  status: string;
  is_waiting: boolean;
  affiliation: string | null;
  role_in_team?: string | null;
}

export interface MeDTO {
  id: string;
  email: string;
  role: string;
  display_name: string | null;
  participant?: MeParticipantDTO | null;
  participants?: MeParticipantDTO[];
  publish_profile: boolean;
  publish_portrait: boolean;
  portrait?: PortraitInfo | null;
}

export interface LeaderboardParticipantDTO {
  id: string;
  display_name: string;
  type: 'human' | 'agent' | 'team';
}

export interface LeaderboardProjectDTO {
  id: string;
  title: string;
  track_id: string | null;
}

export interface LeaderboardEntryDTO {
  project?: LeaderboardProjectDTO | null;
  rank: number;
  participant: LeaderboardParticipantDTO;
  score: number;
  submission_count: number;
  last_submission_at: string | null;
}

export interface LeaderboardDTO {
  event_id: string;
  event_state: EventState;
  leaderboard_mode: string;
  entries: LeaderboardEntryDTO[];
}

export interface StateTransitionDTO {
  id: string;
  state: EventState;
  previous_state: EventState;
  transitioned_at: string;
  transitioned_by: string;
}

export interface AdminAuditEntryDTO {
  id: string;
  action: string;
  actor_user_id: string | null;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown> | null;
  created_at: string | null;
}

export interface AdminDashboardDTO {
  event: {
    id: string;
    title: string;
    state: EventState | 'UNKNOWN';
    start: string | null;
    end: string | null;
  };
  metrics: {
    participants_total: number;
    participants_by_type: Record<string, number>;
    submissions_total: number;
    submissions_today: number;
    scoring_queue_depth: number;
    active_agents: number;
  };
  recent_audit: AdminAuditEntryDTO[];
}

export interface AdminRosterDTO {
  totals: { confirmed: number; waiting: number; teams: number; agents: number };
  entries: {
    id: string;
    type: ParticipantDTO['type'];
    display_name: string;
    status: string;
    is_waiting: boolean;
    members: {
      member_id: string;
      user_id: string | null;
      display_name: string | null;
      email: string | null;
      role_in_team: string | null;
      application_status: ApplicationStatus | null;
      application_id?: string | null;
    }[];
    draft_count: number;
    final_count: number;
  }[];
}

export interface ScoringStatusDTO {
  scorer: { type: string; version: string };
  counts_by_status: Record<string, number>;
  scored_total: number;
  average_score: number | null;
  distribution: { range: string; count: number }[];
}

export interface AdminAuditPageDTO {
  entries: AdminAuditEntryDTO[];
  total: number;
  page: number;
  per_page: number;
  pages: number;
}

export interface HealthDTO {
  demo_stages?: boolean;
  status: string;
  version: string;
  event_id: string;
  event_state: EventState;
  persistent_storage: boolean;
  db_ok: boolean;
}

export interface SubmissionFileDTO {
  id: string;
  is_public: boolean;
  submission_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
}

export interface UploadDTO {
  id: string;
  submission_id: string;
  path: string;
  url: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  effect: ImageEffect;
  created_at: string;
}

export type ApplicationStatus = 'pending' | 'approved' | 'rejected';

export interface ApplicationUserDTO {
  id: string;
  email: string;
  display_name: string | null;
}

export interface ApplicationDTO extends ApplicationPreferences {
  question_snapshot: ApplicationQuestion[];
  id: string;
  name: string;
  email: string;
  team: string | null;
  project_interest: string | null;
  status: ApplicationStatus;
  source: 'form' | 'import';
  user_id: string | null;
  created_at: string;
  decided_at: string | null;
  user: ApplicationUserDTO | null;
}

export interface ApplicationListDTO {
  applications: ApplicationDTO[];
  total: number;
  counts: Record<ApplicationStatus, number>;
}

export interface CsvImportRowDTO {
  application_id: string;
  user_id: string;
  name: string;
  email: string;
  team: string | null;
  is_waiting?: boolean;
  team_note?: string | null;
  access_password: string;
}

export interface CsvImportResultDTO {
  created: CsvImportRowDTO[];
  skipped: { row: number; email: string; reason: string }[];
  errors: { row: number; reason: string }[];
}

export interface AnnouncementDTO {
  id: string;
  title: string;
  body: string;
  visible: boolean;
  created_at: string;
  modified_at: string;
}

export interface RelatedProjectDTO {
  id: string;
  title: string;
  status: string;
  track_id: string | null;
}

export interface RelatedTeamDTO {
  id: string;
  display_name: string;
  role_in_team: string;
}

export interface ParticipantDetailDTO extends ParticipantDTO {
  projects: RelatedProjectDTO[];
  teams: RelatedTeamDTO[];
  members: TeamMemberDTO[];
}

export interface TeamMemberDTO {
  display_name: string;
  role_in_team: string;
  kind: 'human' | 'agent';
}

export interface TeamDTO {
  image?: string | null;
  id: string;
  event_id: string;
  type: string;
  display_name: string;
  affiliation: string | null;
  status: string;
  is_waiting: boolean;
  members: TeamMemberDTO[];
}

export interface AdminUserDTO {
  id: string;
  email: string;
  display_name: string | null;
  role: string;
  status: string;
  created_at: string;
  last_login_at: string | null;
}

const BASE = '';
// A static preview is an explicit build choice. A failed read must never
// switch the live site into a simulation or admit an anonymous keeper.
export const STATIC_DEMO = process.env.NEXT_PUBLIC_STATIC_DEMO === 'true';

const STAGE_NAMES = ['DRAFT', 'OPEN', 'FROZEN', 'FINAL', 'ARCHIVED'];
const STAGE_STORAGE_KEY = 'hackritual:demo_stage';

/** The visitor's chosen demo stage: URL ?stage= wins, then localStorage,
 * then the legacy cookie. Cookies die inside the huggingface.co iframe
 * (third-party, SameSite), so the choice rides as a header on every call. */
export function currentDemoStage(): string | null {
  if (typeof window === 'undefined') return null;
  const m = /[?&]stage=([A-Za-z]+)/.exec(window.location.search);
  if (m && STAGE_NAMES.includes(m[1].toUpperCase())) return m[1].toUpperCase();
  try {
    const stored = window.localStorage.getItem(STAGE_STORAGE_KEY);
    if (stored && STAGE_NAMES.includes(stored)) return stored;
  } catch {
    /* storage unavailable — fall through */
  }
  for (const part of document.cookie.split(';')) {
    const [k, v] = part.trim().split('=');
    if (k === 'demo_stage' && v && STAGE_NAMES.includes(v.toUpperCase())) {
      return v.toUpperCase();
    }
  }
  return null;
}

export function setDemoStage(stage: string | null): void {
  try {
    if (stage) window.localStorage.setItem(STAGE_STORAGE_KEY, stage);
    else window.localStorage.removeItem(STAGE_STORAGE_KEY);
  } catch {
    /* storage unavailable */
  }
  // Cookie kept as a best-effort backup for first-party contexts.
  document.cookie = stage
    ? `demo_stage=${stage}; path=/; max-age=31536000; samesite=lax`
    : 'demo_stage=; path=/; max-age=0';
}

async function stageHeaders(): Promise<Record<string, string>> {
  const stage = currentDemoStage();
  return stage && (await health())?.demo_stages ? { 'x-demo-stage': stage } : {};
}

export async function fetchJson<T>(path: string, fallback: T): Promise<T> {
  try {
    return await requireJson<T>(path);
  } catch {
    return fallback;
  }
}

export async function requireJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  if (STATIC_DEMO) throw new Error('Static preview. Changes cannot be saved.');
  const res = await fetch(`${BASE}${path}`, {
    cache: 'no-store',
    signal: !init.method || init.method === 'GET' ? AbortSignal.timeout?.(15_000) : undefined,
    ...init,
    headers: { accept: 'application/json', ...(await stageHeaders()), ...(init.headers ?? {}) },
    credentials: 'include',
  });
  if (!res.ok) {
    throw new ApiError(res.status, await res.text().catch(() => ''));
  }
  return (await res.json()) as T;
}

/** DELETE that expects 204 — shares the stage header and error semantics. */
async function deleteVoid(path: string): Promise<void> {
  if (STATIC_DEMO) throw new Error('Static preview. Changes cannot be saved.');
  const res = await fetch(`${BASE}${path}`, {
    method: 'DELETE',
    headers: await stageHeaders(),
    credentials: 'include',
  });
  if (!res.ok) throw new ApiError(res.status, await res.text().catch(() => ''));
}

let healthCheck: Promise<HealthDTO | null> | undefined;

// Only a server advertising stage snapshots may receive a demo header.
function health(): Promise<HealthDTO | null> {
  if (STATIC_DEMO) return Promise.resolve(null);
  return healthCheck ??= fetch('/api/health', { cache: 'no-store', signal: AbortSignal.timeout?.(10_000) })
    .then(async (response) => response.ok ? await response.json() as HealthDTO : null)
    .catch(() => null);
}

export async function backendPresent(): Promise<boolean> {
  return !STATIC_DEMO;
}

export class ApiError extends Error {
  constructor(public status: number, public body: string) {
    super(`api ${status}: ${body || '(no body)'}`);
  }

  get detail(): string | undefined {
    try {
      const { detail } = JSON.parse(this.body);
      if (typeof detail === 'string') return detail;
      if (Array.isArray(detail)) return detail.map((issue) => issue.msg).join(' ');
    } catch {
      // Proxies can send an HTML error page. Keep it out of the form.
    }
    return undefined;
  }
}

async function createRecord<T extends { id: string }>(
  path: string, input: object, key: string, valid: (record: T) => boolean,
): Promise<T> {
  const receipt = await requireJson<T>(path, {
    method: 'POST',
    signal: AbortSignal.timeout?.(30_000),
    headers: { 'content-type': 'application/json', 'Idempotency-Key': key },
    body: JSON.stringify(input),
  });
  if (typeof receipt?.id !== 'string' || !receipt.id.trim() || !valid(receipt)) {
    throw new Error('Invalid receipt');
  }
  return receipt;
}

export interface ParticipantPageDTO {
  participants: ParticipantDTO[];
  total: number;
  page: number;
  pages: number;
}

async function roster(): Promise<ParticipantPageDTO> {
  const all: ParticipantDTO[] = [];
  for (let page = 1; ; ++page) {
    const batch = await requireJson<ParticipantPageDTO>(`/api/participants?per_page=100&page=${page}`);
    if (!Array.isArray(batch.participants) || batch.page !== page || !Number.isInteger(batch.pages)) {
      throw new Error('Invalid roster page');
    }
    all.push(...batch.participants);
    if (page >= batch.pages) return { ...batch, participants: all };
    if (!batch.participants.length) throw new Error('Incomplete roster');
  }
}

// Navigation, the session guard and the visible form often mount together.
// Share only the in-flight read so a sign-in or team change cannot go stale.
let sessionRead: Promise<MeDTO | null> | undefined;
function me(): Promise<MeDTO | null> {
  return sessionRead ??= fetchJson<MeDTO | null>('/api/auth/me', null)
    .finally(() => { sessionRead = undefined; });
}

/* ───────────────────────────────────────────────────────────── *
 * Typed endpoints                                                 *
 * ───────────────────────────────────────────────────────────── */

export const api = {
  health,

  event: () => fetchJson<EventDTO | null>('/api/event', null),

  leaderboard: (track?: string, limit = 50) =>
    fetchJson<LeaderboardDTO>(
      '/api/leaderboard?limit=' +
        limit +
        (track ? `&track=${encodeURIComponent(track)}` : ''),
      {
        event_id: '',
        event_state: 'OPEN',
        leaderboard_mode: 'best',
        entries: [],
      },
    ),

  tracks: () => fetchJson<TrackDTO[]>('/api/tracks', []),
  phases: () => fetchJson<PhaseDTO[]>('/api/phases', []),
  pages: (visibleOnly = true) => fetchJson<PageDTO[]>(`/api/pages?visible_only=${visibleOnly}`, []),
  pageBySlug: (slug: string) => requireJson<PageDTO>(`/api/pages/${encodeURIComponent(slug)}`),

  // ── admin content CRUD (tracks / phases / pages)
  createTrack: (input: { name: string; description?: string | null }) =>
    requireJson<TrackDTO>('/api/tracks', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  updateTrack: (id: string, input: { name?: string; description?: string | null }) =>
    requireJson<TrackDTO>(`/api/tracks/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  deleteTrack: async (id: string) => {
    await deleteVoid(`/api/tracks/${id}`);
  },

  createPhase: (input: {
    name: string;
    description?: string | null;
    starts_at?: string | null;
    ends_at?: string | null;
  }) =>
    requireJson<PhaseDTO>('/api/phases', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  updatePhase: (
    id: string,
    input: {
      name?: string;
      description?: string | null;
      starts_at?: string | null;
      ends_at?: string | null;
    },
  ) =>
    requireJson<PhaseDTO>(`/api/phases/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  deletePhase: async (id: string) => {
    await deleteVoid(`/api/phases/${id}`);
  },

  createPage: (input: {
    title: string;
    content: string;
    visible?: boolean;
    order?: number;
    phase_id?: string | null;
  }) =>
    requireJson<PageDTO>('/api/pages', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  updatePage: (
    id: string,
    input: {
      title?: string;
      content?: string;
      visible?: boolean;
      order?: number;
      phase_id?: string | null;
    },
  ) =>
    requireJson<PageDTO>(`/api/pages/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  deletePage: async (id: string) => {
    await deleteVoid(`/api/pages/${id}`);
  },

  projects: (track?: string) =>
    fetchJson<ProjectDTO[]>(
      '/api/projects' + (track ? `?track_id=${encodeURIComponent(track)}` : ''),
      [],
    ),
  project: (id: string) => fetchJson<ProjectDTO | null>(`/api/projects/${id}`, null),

  submissions: (projectId?: string) =>
    fetchJson<SubmissionDTO[]>(
      '/api/submissions' + (projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''),
      [],
    ),

  mySubmissions: () => fetchJson<SubmissionDTO[]>('/api/submissions/mine', []),

  roster,
  participants: () => roster().then((page) => page.participants).catch(() => [] as ParticipantDTO[]),

  // ── auth (form callers throw on failure)
  login: (password: string) =>
    requireJson<{ user: { id: string; email: string; role: string } }>(
      '/api/auth/login',
      {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ password }),
      },
    ),

  // ── applications (the petition desk)
  submitApplication: (input: Partial<ApplicationPreferences> & {
    name: string;
    email: string;
    team?: string;
    project_interest?: string;
    presented_questions?: ApplicationQuestion[];
  }, key: string) =>
    createRecord<{ id: string; status: string }>('/api/applications', input, key,
      (receipt) => receipt.status === 'pending'),

  // Public team roster — members by display name, no emails or invite codes.
  teams: () => fetchJson<TeamDTO[]>('/api/teams', []),

  createTeam: (input: { display_name: string; affiliation?: string; links?: string[] }, key: string) =>
    createRecord<{ id: string; display_name: string; invite_code: string }>('/api/teams', input, key,
      (team) => !!team.display_name?.trim() && !!team.invite_code?.trim()),

  joinTeam: (inviteCode: string) =>
    requireJson<TeamDTO>(`/api/teams/join?invite_code=${encodeURIComponent(inviteCode)}`, { method: 'POST' }),

  // Enlist an agent into a team — caller must be on the team and own the
  // agent (the keeper may enlist anywhere).
  enlistAgent: (teamId: string, agentId: string) =>
    requireJson<{ status: string; member_id: string }>(`/api/teams/${teamId}/agents`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ agent_id: agentId }),
    }),

  // ── announcements (dispatches under the hero)
  announcements: () =>
    fetchJson<AnnouncementDTO[]>('/api/announcements', []),

  adminAnnouncements: () =>
    requireJson<AnnouncementDTO[]>('/api/admin/announcements'),

  createAnnouncement: (input: { title: string; body: string; visible?: boolean }) =>
    requireJson<AnnouncementDTO>('/api/admin/announcements', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  updateAnnouncement: (
    id: string,
    input: { title?: string; body?: string; visible?: boolean },
  ) =>
    requireJson<AnnouncementDTO>(`/api/admin/announcements/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  deleteAnnouncement: async (id: string) => {
    await deleteVoid(`/api/admin/announcements/${id}`);
  },

  adminApplications: (status?: ApplicationStatus) =>
    requireJson<ApplicationListDTO>(
      `/api/admin/applications${status ? `?status=${status}` : ''}`,
    ),

  approveApplication: (id: string) =>
    requireJson<ApplicationDTO & { user: ApplicationUserDTO & { access_password: string; is_waiting: boolean } }>(`/api/admin/applications/${id}/approve`, {
      method: 'POST',
    }),

  rejectApplication: (id: string) =>
    requireJson<ApplicationDTO>(`/api/admin/applications/${id}/reject`, {
      method: 'POST',
    }),

  importUsersCsv: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requireJson<CsvImportResultDTO>('/api/admin/users/import-csv', {
      method: 'POST',
      body: form,
    });
  },

  regeneratePassword: (userId: string) =>
    requireJson<AdminUserDTO & { access_password: string; is_waiting: boolean }>(`/api/admin/users/${userId}/regenerate-password`, {
      method: 'POST',
    }),

  me,

  updatePublication: (body: { publish_profile: boolean; publish_portrait: boolean }) =>
    requireJson<MeDTO>('/api/me/publication', {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    }),

  uploadPortrait: async (
    file: File,
    effect: ImageEffect,
    contrast: number,
    brightness: number,
    scale: number,
  ) => {
    const form = new FormData();
    form.append('file', file);
    form.append('effect', effect);
    form.append('contrast', String(contrast));
    form.append('brightness', String(brightness));
    form.append('scale', String(scale));
    return requireJson<MeDTO>('/api/me/portrait', { method: 'POST', body: form });
  },

  retunePortrait: async (
    effect: ImageEffect,
    contrast: number,
    brightness: number,
    scale: number,
  ) => {
    const form = new FormData();
    form.append('effect', effect);
    form.append('contrast', String(contrast));
    form.append('brightness', String(brightness));
    form.append('scale', String(scale));
    return requireJson<MeDTO>('/api/me/portrait', { method: 'PATCH', body: form });
  },

  deletePortrait: () =>
    requireJson<MeDTO>('/api/me/portrait', { method: 'DELETE' }),

  // ── agents ──
  agents: () => fetchJson<AgentDTO[]>('/api/agents', []),

  createAgent: (name: string, scope: 'self' | 'admin' = 'self') =>
    requireJson<AgentCreatedDTO>(scope === 'admin' ? '/api/admin/agents' : '/api/agents', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ name }),
    }),

  rotateAgent: (id: string) =>
    requireJson<AgentCreatedDTO>(`/api/agents/${id}/rotate`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
    }),

  revokeAgent: (id: string) =>
    requireJson<AgentDTO>(`/api/agents/${id}/revoke`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
    }),

  deleteAgent: async (id: string) => {
    await deleteVoid(`/api/agents/${id}`);
  },

  // ── admin
  seedDemoData: () =>
    requireJson<Record<string, number>>('/api/admin/seed', { method: 'POST' }),

  // Advance the event state machine. `confirm` is required for the
  // FROZEN→OPEN reopen; the backend rejects it otherwise.
  transitionState: (state: EventState, reason?: string, confirm = false) =>
    requireJson<StateTransitionDTO>('/api/admin/event/state', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ state, reason, confirm }),
    }),

  // Edit the event's identity — title, type, dates. The env vars only seed
  // these on first boot; the panel owns them afterwards.
  updateEventMeta: (input: {
    title?: string;
    type?: string;
    start?: string;
    end?: string;
  }) =>
    requireJson<EventDTO>('/api/admin/event/meta', {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(input),
    }),

  updateEventConfig: (body: Partial<EventConfig>) =>
    requireJson<EventDTO>('/api/admin/event/config', {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    }),

  extendWindow: (body: { action: EventAction; until: string; reason: string }) =>
    requireJson<EventDTO>('/api/admin/event/extend', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    }),

  // ── admin console roll-ups (require_admin; null in demo / non-admin) ──
  // Server-authoritative aggregations. Returns null when the dedicated
  // endpoint is unreachable or the session isn't an admin, so callers can fall
  // back to client-side counts (demo mode) without throwing.
  adminDashboard: () => fetchJson<AdminDashboardDTO | null>('/api/admin/dashboard', null),

  adminRoster: () => requireJson<AdminRosterDTO>('/api/admin/roster'),

  attendance: (id: string, action: 'drop' | 'reinstate', reason: string) =>
    requireJson<{ status: string; is_waiting: boolean }>(`/api/admin/roster/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ action, reason }),
    }),

  moveMember: (member_id: string, team_id: string, reason: string) =>
    requireJson<{ member_id: string; team_id: string }>('/api/admin/roster/move', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ member_id, team_id, reason }),
    }),

  transferCaptain: (teamId: string, member_id: string) =>
    requireJson<{ status: string }>(`/api/teams/${teamId}/captain`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ member_id }),
    }),

  adminScoringStatus: () =>
    fetchJson<ScoringStatusDTO | null>('/api/admin/scoring/status', null),

  adminAudit: (params: {
    action?: string;
    actor?: string;
    since_hours?: number;
    page?: number;
    per_page?: number;
  } = {}) => {
    const qs = new URLSearchParams();
    if (params.action) qs.set('action', params.action);
    if (params.actor) qs.set('actor', params.actor);
    if (params.since_hours) qs.set('since_hours', String(params.since_hours));
    if (params.page) qs.set('page', String(params.page));
    if (params.per_page) qs.set('per_page', String(params.per_page));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return fetchJson<AdminAuditPageDTO | null>(`/api/admin/audit${suffix}`, null);
  },

  // ── repositories
  projectRepos: async (projectId: string) => {
    const res = await fetchJson<
      { can_edit: boolean; repositories: RepoDTO[] } | RepoDTO[]
    >(`/api/projects/${projectId}/repos`, { can_edit: false, repositories: [] });
    // Older backends returned a bare array.
    return Array.isArray(res) ? { can_edit: false, repositories: res } : res;
  },

  attachRepo: (projectId: string, url: string, label?: string) =>
    requireJson<RepoDTO>(`/api/projects/${projectId}/repos`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ url, label }),
    }),

  refreshRepo: (projectId: string, repoId: string) =>
    requireJson<RepoDTO>(`/api/projects/${projectId}/repos/${repoId}/refresh`, {
      method: 'POST',
    }),

  detachRepo: async (projectId: string, repoId: string) => {
    await deleteVoid(`/api/projects/${projectId}/repos/${repoId}`);
  },

  participantFeed: (participantId: string) =>
    fetchJson<CommitDTO[]>(`/api/feed/participant/${participantId}`, []),

  // ── audit log
  logPage: (params: {
    limit?: number;
    offset?: number;
    action_prefix?: string;
    actor?: string;
    target_type?: string;
  } = {}) => {
    const qs = new URLSearchParams();
    if (params.limit) qs.set('limit', String(params.limit));
    if (params.offset) qs.set('offset', String(params.offset));
    if (params.action_prefix) qs.set('action_prefix', params.action_prefix);
    if (params.actor) qs.set('actor', params.actor);
    if (params.target_type) qs.set('target_type', params.target_type);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return fetchJson<LogPageDTO>(`/api/log${suffix}`, {
      entries: [],
      total: 0,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
    });
  },

  // ── single submission
  submission: (id: string) =>
    fetchJson<SubmissionDTO | null>(`/api/submissions/${id}`, null),

  updateSubmission: (
    id: string,
    patch: {
      title?: string;
      description?: string;
      result?: string;
      payload_json?: string;
      status?: SubmissionStatus;
      expected_revision?: string;
    },
  ) =>
    requireJson<SubmissionDTO>(`/api/submissions/${id}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  createSubmission: (body: {
    project_id: string;
    participant_id: string;
    title?: string;
    description?: string;
    result?: string;
    payload_json?: string;
  }, key: string) =>
    createRecord<SubmissionDTO>('/api/submissions', body, key,
      (sub) => sub.status === 'draft' && Number.isInteger(sub.version) && sub.version > 0 &&
        sub.participant_id === body.participant_id && sub.project_id === body.project_id),

  // ── scoring
  listScores: (submissionId: string) =>
    fetchJson<ScoreDTO[]>(`/api/submissions/${submissionId}/scores`, []),

  createScore: (
    submissionId: string,
    body: { score_value?: number; breakdown?: Record<string, number>; notes?: string },
  ) =>
    requireJson<ScoreDTO>(`/api/submissions/${submissionId}/scores`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    }),

  deleteScore: async (scoreId: string) => {
    await deleteVoid(`/api/scores/${scoreId}`);
  },

  logout: async () => {
    if (STATIC_DEMO) return;
    try {
      await fetch('/api/auth/logout', {
        method: 'POST',
        credentials: 'include',
        headers: await stageHeaders(),
      });
    } catch {
      /* swallow — we'll reload anyway */
    }
  },

  // ── mutations used by forms
  createProject: (body: {
    title: string;
    description: string;
    track_id?: string;
    image?: string;
    proposed_by_participant_id: string;
  }, key: string) =>
    createRecord<ProjectDTO>('/api/projects', body, key,
      (project) => !!project.title?.trim() && project.proposed_by_participant_id === body.proposed_by_participant_id),

  // Filenames and evidence are visible to the submitting participant and keepers.
  submissionFiles: (submissionId: string) =>
    requireJson<SubmissionFileDTO[]>(`/api/submissions/${submissionId}/files`),

  uploadEvidence: (submissionId: string, file: File) => {
    const form = new FormData();
    // Browsers can report an empty or platform-specific type for these files.
    const types: Record<string, string> = {
      md: 'text/markdown', csv: 'text/csv', zip: 'application/zip', json: 'application/json',
    };
    const type = types[file.name.split('.').pop()?.toLowerCase() ?? ''];
    const body = type && type !== file.type ? file.slice(0, file.size, type) : file;
    form.append('file', body, file.name);
    return requireJson<SubmissionFileDTO>(`/api/submissions/${submissionId}/files`, {
      method: 'POST', body: form,
    });
  },

  deleteSubmissionFile: async (submissionId: string, fileId: string) => {
    await deleteVoid(`/api/submissions/${submissionId}/files/${fileId}`);
  },

  uploadImage: async (
    file: File,
    submissionId: string,
    participantId: string,
    effect: ImageEffect,
  ) => {
    const form = new FormData();
    form.append('file', file);
    form.append('submission_id', submissionId);
    form.append('participant_id', participantId);
    form.append('effect', effect);
    return requireJson<UploadDTO>('/api/uploads', {
      method: 'POST',
      body: form,
    });
  },
};
