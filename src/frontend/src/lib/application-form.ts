import { requireJson, type ApplicationListDTO } from './api';

export const QUESTION_TYPES = {
  short_text: 'Short text',
  long_text: 'Long text',
  number: 'Number',
  boolean: 'Yes or no',
  single_choice: 'Choose one',
  multiple_choice: 'Choose several',
};

export interface ApplicationQuestion {
  id: string;
  label: string;
  type: keyof typeof QUESTION_TYPES;
  options: string[];
  required: boolean;
}

export type Answer = string | number | boolean | string[];

export interface ApplicationPreferences {
  answers: Record<string, Answer>;
  skills: string[];
  ranked_project_interests: string[];
  publish_profile: boolean;
  publish_portrait: boolean;
}

export const applicationForm = {
  questions: () => requireJson<ApplicationQuestion[]>('/api/applications/questions'),
  save: (questions: ApplicationQuestion[], previous: ApplicationQuestion[]) =>
    requireJson<ApplicationQuestion[]>('/api/admin/applications/questions', {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ questions, previous_questions: previous }),
    }),
  export: () => requireJson<ApplicationListDTO>('/api/admin/applications/export'),
};
