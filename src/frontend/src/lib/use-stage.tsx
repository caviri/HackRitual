'use client';

import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
  type ReactNode,
} from 'react';
import { usePathname } from 'next/navigation';
import { api, currentDemoStage, STATIC_DEMO, type EventAction, type EventDTO, type EventState } from './api';
import { getStageData, STATES, type StageData } from './mocks';
import { ACTIONS, deadlineFor } from './time';

type EventInfo = {
  // undefined while loading, null if the last read failed.
  event: EventDTO | null | undefined;
  stage: StageData;
  can: (action: EventAction) => boolean;
  refresh: () => Promise<void>;
  changed: (updated: EventDTO) => void;
};

const EventContext = createContext<EventInfo | null>(null);

export function useEvent(): EventInfo {
  const context = useContext(EventContext);
  if (!context) throw new Error('Missing EventProvider');
  return context;
}

export function useStage(): StageData {
  return useEvent().stage;
}

// Read the clock at submission time too. A background tab can sleep through
// both the scheduled boundary and the next event poll.
function permits(event: EventDTO | null | undefined, action: EventAction) {
  if (!event) return false;
  const deadline = deadlineFor(event, action);
  if (deadline && Date.now() >= Date.parse(deadline)) return false;
  const permitted = event.actions?.[action];
  if (permitted !== undefined) return permitted;
  if (action === 'submit') return event.state === 'OPEN';
  if (event.state !== 'DRAFT' && event.state !== 'OPEN') return false;
  if (action === 'register' && !event.config?.registration_open) return false;
  return true;
}

function nextBoundary(event: EventInfo['event']) {
  if (!event || !['DRAFT', 'OPEN'].includes(event.state)) return NaN;
  const times = ACTIONS.flatMap((action) => [
    event.action_windows?.[action]?.starts_at, deadlineFor(event, action),
  ]);
  if (event.auto_transitions && event.state === 'DRAFT') times.push(event.start);
  const now = Date.now();
  return Math.min(...times.map((iso) => Date.parse(iso ?? '')).filter((ms) => ms > now));
}

/** One event read and refresh loop for the header, footer, forms and console. */
export function EventProvider({ children }: { children: ReactNode }) {
  const [event, setEvent] = useState<EventDTO | null>();
  const [preview, setPreview] = useState<EventState>('OPEN');
  const revision = useRef(0);
  const channel = useRef<BroadcastChannel>();
  const pathname = usePathname();

  const refresh = useCallback(async () => {
    if (STATIC_DEMO) {
      setPreview((currentDemoStage() as EventState | null) ?? 'OPEN');
      return;
    }
    const request = ++revision.current;
    const result = await api.event();
    if (request !== revision.current) return;
    setEvent(result && STATES.includes(result.state) ? result : null);
  }, []);

  const changed = useCallback((updated: EventDTO) => {
    ++revision.current;
    setEvent(updated);
    channel.current?.postMessage('refresh');
  }, []);

  useEffect(() => {
    void refresh();
  }, [pathname, refresh]);

  useEffect(() => {
    if (STATIC_DEMO) return;
    const resume = () => { if (!document.hidden) void refresh(); };
    const poll = setInterval(resume, 30_000);
    window.addEventListener('focus', resume);
    window.addEventListener('online', resume);
    document.addEventListener('visibilitychange', resume);
    if (typeof BroadcastChannel !== 'undefined') {
      channel.current = new BroadcastChannel('hackritual:event');
      channel.current.onmessage = refresh;
    }
    return () => {
      clearInterval(poll);
      window.removeEventListener('focus', resume);
      window.removeEventListener('online', resume);
      document.removeEventListener('visibilitychange', resume);
      channel.current?.close();
    };
  }, [refresh]);

  // Re-evaluate permissions at the absolute deadline even if a server state
  // transition has yet to run. Polling alone could leave a form open for 30s.
  const boundary = nextBoundary(event);
  useEffect(() => {
    if (!Number.isFinite(boundary) || boundary <= Date.now()) return;
    const clock = setInterval(() => {
      if (Date.now() < boundary) return;
      clearInterval(clock);
      setEvent((previous) => previous && { ...previous });
      void refresh();
    }, 1000);
    return () => clearInterval(clock);
  }, [boundary, refresh]);

  const context = useMemo<EventInfo>(() => {
    const stage = getStageData(event?.state ?? (STATIC_DEMO ? preview : 'DRAFT'));
    return {
      event,
      stage: event ? { ...stage, hero: { ...stage.hero, titleBottom: event.title } } : stage,
      can: (action) => permits(event, action),
      refresh,
      changed,
    };
  }, [event, preview, refresh, changed]);

  return <EventContext.Provider value={context}>{children}</EventContext.Provider>;
}
