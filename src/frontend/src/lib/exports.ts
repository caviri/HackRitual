import { requireJson } from './api';

export type ExportMode = 'public' | 'private';

export interface ExportOptions {
  redaction_mode: ExportMode;
  include_audit: boolean;
}

export interface ExportPreview {
  counts: Record<string, number>;
  estimated_size_mb: number;
}

export interface ExportReceipt {
  status: 'ready';
  redaction_mode: ExportMode;
  export_id: string;
  download_url: string;
  size_bytes: number;
}

const path = '/api/admin/export';

export async function previewExport(options: ExportOptions) {
  const query = new URLSearchParams({
    redaction_mode: options.redaction_mode,
    include_audit: String(options.include_audit),
  });
  const data = await requireJson<ExportPreview>(`${path}/preview?${query}`);
  const required = ['participants', 'teams', 'agents', 'submissions', 'scores'];
  if (options.include_audit) required.push('audit_log');
  if (!data?.counts || !Number.isFinite(data.estimated_size_mb) || data.estimated_size_mb < 0
    || !required.every((key) => Number.isSafeInteger(data.counts[key]) && data.counts[key] >= 0)) {
    throw new Error('Incomplete export preview');
  }
  return data;
}

export async function createExport(options: ExportOptions) {
  const data = await requireJson<ExportReceipt>(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(options),
    signal: AbortSignal.timeout?.(60_000),
  });
  if (data?.status !== 'ready' || data.redaction_mode !== options.redaction_mode
    || !Number.isSafeInteger(data.size_bytes) || data.size_bytes < 1
    || typeof data.export_id !== 'string' || !/^[a-zA-Z0-9_-]+$/.test(data.export_id)
    || data.download_url !== `${path}/${data.export_id}/download`) {
    throw new Error('Invalid export receipt');
  }
  return data;
}
