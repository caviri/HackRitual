'use client';

import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { fetchJson, STATIC_DEMO } from './api';
import type { ThemeId } from './theme';
import { useEvent } from './use-stage';

export interface PublicPreset {
  theme: ThemeId;
  welcome: string;
  location: string;
  application_intro: string;
  organizer_email: string;
  credential_subject: string;
  credential_intro: string;
}

const PresetContext = createContext<PublicPreset | null>(null);

export function usePreset() {
  return useContext(PresetContext);
}

/** One optional public read shared by the footer, home, forms and message composer. */
export function PresetProvider({ children }: { children: ReactNode }) {
  const { event } = useEvent();
  const [preset, setPreset] = useState<PublicPreset | null>(null);
  useEffect(() => {
    if (STATIC_DEMO || !event?.id) return;
    let disposed = false;
    void fetchJson<PublicPreset | null>('/api/event/preset', null).then((value) => {
      if (!disposed) setPreset(value && !Array.isArray(value) ? value : null);
    });
    return () => { disposed = true; };
  }, [event?.id, event?.title]);
  return <PresetContext.Provider value={preset}>{children}</PresetContext.Provider>;
}
