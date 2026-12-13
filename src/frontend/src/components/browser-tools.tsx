'use client';

import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, currentDemoStage, STATIC_DEMO, type MeDTO } from '../lib/api';
import { useEvent } from '../lib/use-stage';
import { browserContext, installTools, type Review } from '../lib/webmcp';

type Pending = Review & { finish: (accepted: boolean) => void };
type Notice = { message: string; download?: string };

export function BrowserTools() {
  const { event, can, changed } = useEvent();
  const pathname = usePathname();
  const [account, setAccount] = useState<(Pick<MeDTO, 'id' | 'role'> & { eligible: boolean }) | null>();
  const [view, setView] = useState<Pending>();
  const [result, setResult] = useState<Notice>();
  const pending = useRef<Pending>();
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (STATIC_DEMO || !browserContext()) return;
    let version = 0;
    async function checkSession() {
      const read = ++version;
      const [user, health] = await Promise.all([api.me(), api.health()]);
      if (read !== version) return;
      if (!health || (health.demo_stages && currentDemoStage())) {
        setAccount(undefined);
        return;
      }
      setAccount(
        user && {
          id: user.id,
          role: user.role,
          eligible: !!user.participants?.some((p) => p.status === 'active' && !p.is_waiting),
        },
      );
    }
    void checkSession();
    window.addEventListener('hackritual:signed-in', checkSession);
    window.addEventListener('focus', checkSession);
    return () => {
      ++version;
      window.removeEventListener('hackritual:signed-in', checkSession);
      window.removeEventListener('focus', checkSession);
    };
  }, [pathname]);

  const review = useCallback(
    (request: Review, signal: AbortSignal) =>
      new Promise<boolean>((resolve) => {
        if (pending.current || signal.aborted) {
          resolve(false);
          return;
        }
        function finish(accepted: boolean) {
          if (pending.current?.finish !== finish) return;
          clearTimeout(timeout);
          signal.removeEventListener('abort', cancel);
          pending.current = undefined;
          setView(undefined);
          resolve(accepted);
        }
        const cancel = () => finish(false);
        const timeout = setTimeout(cancel, 120_000);
        signal.addEventListener('abort', cancel);
        pending.current = { ...request, finish };
        setResult(undefined);
        setView(pending.current);
      }),
    [],
  );

  const eventId = event?.id;
  const canPropose = !!account?.eligible && can('propose');
  const canSubmit = !!account?.eligible && can('submit');
  const canConfigure = event?.state === 'DRAFT' || event?.state === 'OPEN';
  const accountId = account?.id;
  const role = account?.role;
  const ready = account !== undefined;
  useEffect(() => {
    const context = browserContext();
    if (!context || !ready || !eventId) return;
    return installTools(context, {
      account: accountId && role ? { id: accountId, role } : null,
      eventId,
      changed,
      canPropose,
      canSubmit,
      canConfigure,
      review,
      notice: (message, download) => setResult({ message, download }),
    });
  }, [ready, eventId, accountId, role, changed, canPropose, canSubmit, canConfigure, review, pathname]);

  useEffect(() => {
    setResult(undefined);
  }, [pathname, accountId]);

  useEffect(() => {
    const element = dialog.current;
    if (!view || !element) return;
    element.showModal();
    element.querySelector('button')?.focus();
    return () => element.close();
  }, [view]);

  if (view)
    return (
      <dialog
        ref={dialog}
        aria-labelledby="tool-review-title"
        aria-describedby="tool-review-note"
        onCancel={(e) => {
          e.preventDefault();
          view.finish(false);
        }}
        className="m-auto w-[min(32rem,92vw)] bg-bg text-fg border border-rule p-0 backdrop:bg-[rgb(0_0_0_/_0.62)]"
      >
        <div className="flex max-h-[88dvh] flex-col">
          <header className="px-5 pt-5 pb-3 border-b border-rule">
            <p className="font-mono text-[0.68rem] uppercase tracking-widest text-primary break-words">
              Browser assistant · {event?.title}
            </p>
            <h2 id="tool-review-title" className="font-display text-3xl mt-1">
              {view.title}
            </h2>
          </header>
          <div className="px-5 py-4 overflow-y-auto">
            <dl className="space-y-3">
              {view.fields.map(([label, value], i) => (
                <div key={i}>
                  <dt className="text-xs font-mono text-fg-muted">{label}</dt>
                  <dd className="mt-0.5 text-sm whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
            <p id="tool-review-note" className="mt-5 text-sm leading-relaxed text-fg-muted">
              {view.note}
            </p>
          </div>
          <footer className="flex flex-wrap items-center justify-end gap-3 p-4 border-t border-rule">
            <button className="btn btn-ghost" type="button" onClick={() => view.finish(false)}>
              Cancel
            </button>
            <button
              className="btn"
              type="button"
              onClick={(e) => {
                if (e.isTrusted) view.finish(true);
              }}
            >
              {view.confirm}
            </button>
          </footer>
        </div>
      </dialog>
    );

  if (!result) return null;
  return (
    <div
      role="status"
      className="fixed z-40 inset-x-4 bottom-5 sm:left-auto sm:w-96 border border-rule bg-bg p-4 shadow-lg"
    >
      <p className="font-mono text-[0.68rem] uppercase tracking-widest text-primary">Browser assistant</p>
      <p className="mt-2 text-sm">{result.message}</p>
      <div className="flex items-center justify-between mt-3">
        {result.download && (
          <a href={result.download} download className="text-sm underline">
            Download ZIP
          </a>
        )}
        <button
          type="button"
          className="ml-auto text-xs text-fg-muted underline"
          onClick={() => setResult(undefined)}
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
