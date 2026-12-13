import { requireJson } from './api';

export interface Snapshot {
  name: string;
  created_at: string;
  size_bytes: number;
  download_url: string;
}

export interface BackupStatus {
  backups: Snapshot[];
  age_seconds: number | null;
  scheduled: boolean;
  interval_minutes: number;
  retention: number;
}

const path = '/api/admin/backups';

function validSnapshot(file: Snapshot) {
  return !!file && /^[a-zA-Z0-9_-]+\.zip$/.test(file.name)
    && file.download_url === `${path}/${file.name}/download`
    && Number.isFinite(Date.parse(file.created_at))
    && Number.isSafeInteger(file.size_bytes) && file.size_bytes > 0;
}

export async function backupStatus() {
  const data = await requireJson<BackupStatus>(path);
  if (!Array.isArray(data.backups) || !data.backups.every(validSnapshot)
    || !Number.isSafeInteger(data.retention) || data.retention < 1
    || !Number.isSafeInteger(data.interval_minutes) || typeof data.scheduled !== 'boolean'
    || !(data.age_seconds === null || Number.isSafeInteger(data.age_seconds))) {
    throw new Error('Invalid snapshot inventory');
  }
  return data;
}

export async function createSnapshot() {
  const file = await requireJson<Snapshot>(path, { method: 'POST' });
  if (!validSnapshot(file)) throw new Error('Missing snapshot receipt');
  return file;
}
