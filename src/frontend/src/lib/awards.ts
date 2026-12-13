import { ApiError, requireJson } from './api';

export type AwardAction = 'open' | 'close' | 'publish';
export type Electorate = 'jury' | 'audience';

export interface Nominee {
  submission_id: string;
  project_id: string;
  version: number;
  title: string;
  participant: string;
}

export interface Category {
  id: string;
  title: string;
  criteria: string;
  electorate: Electorate;
  state: 'draft' | 'open' | 'closed' | 'published';
  winners: Nominee[];
}

export interface Ballot extends Category {
  choices: Nominee[];
  voted_for: string | null;
}

export type AwardDraft = Pick<Category, 'title' | 'criteria' | 'electorate'> & {
  judge_ids: string[];
};

export interface AdminCategory extends Category {
  judge_ids: string[];
  nominee_count: number;
  vote_count: number;
}

export interface AwardDesk {
  categories: AdminCategory[];
  judges: { id: string; label: string }[];
}

export interface PublicAwards {
  categories: Category[];
  enabled: boolean;
}

const admin = '/api/admin/awards';

function jsonBody(body: object) {
  return {
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout?.(30_000),
  };
}

export function awardError(error: unknown) {
  return error instanceof ApiError && error.detail
    ? error.detail
    : 'The server did not confirm this action. Refresh to check the record before retrying.';
}

export const awards = {
  list: () => requireJson<PublicAwards>('/api/awards'),
  ballots: () => requireJson<Ballot[]>('/api/awards/ballot'),
  vote: async (id: string, submissionId: string) => {
    const receipt = await requireJson<{ award_id: string; submission_id: string }>(
      `/api/awards/${id}/votes`, { method: 'POST', ...jsonBody({ submission_id: submissionId }) },
    );
    if (receipt.award_id !== id || receipt.submission_id !== submissionId) {
      throw new Error('Missing vote receipt');
    }
    return receipt.submission_id;
  },
  desk: () => requireJson<AwardDesk>(admin),
  save: async (draft: AwardDraft, id?: string) => {
    const record = await requireJson<AdminCategory>(id ? `${admin}/${id}` : admin, {
      method: id ? 'PUT' : 'POST', ...jsonBody(draft),
    });
    if (!record.id || (id && id !== record.id) || record.state !== 'draft') {
      throw new Error('Missing category receipt');
    }
    return record;
  },
  change: async (id: string, action: AwardAction) => {
    const record = await requireJson<AdminCategory>(`${admin}/${id}/${action}`, {
      method: 'POST', signal: AbortSignal.timeout?.(30_000),
    });
    const expected = { open: 'open', close: 'closed', publish: 'published' };
    if (record.id !== id || record.state !== expected[action]) throw new Error('Missing transition receipt');
    return record;
  },
};
