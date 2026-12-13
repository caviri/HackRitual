'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { api, type MeDTO } from '../lib/api';
import { useEvent } from '../lib/use-stage';

const LINKS = [
  { href: '/overview/', label: 'overview' },
  { href: '/projects/', label: 'projects' },
  { href: '/teams/', label: 'teams' },
  { href: '/participants/', label: 'participants' },
  { href: '/leaderboard/', label: 'leaderboard' },
  { href: '/timeline/', label: 'timeline' },
  { href: '/docs/', label: 'handbook' },
];

type NavUser = Pick<MeDTO, 'id' | 'email' | 'role' | 'participant' | 'portrait'>;

export function Nav() {
  const { can } = useEvent();
  const [me, setMe] = useState<NavUser | null>();
  const [open, setOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const popRef = useRef<HTMLDivElement>(null);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const header = useRef<HTMLElement>(null);

  useEffect(() => {
    let initial = true;
    void api.me().then((user) => { if (initial) setMe(user); });
    function signedIn(event: Event) {
      initial = false;
      setMe((event as CustomEvent<NavUser>).detail);
    }
    window.addEventListener('hackritual:signed-in', signedIn);
    return () => {
      initial = false;
      window.removeEventListener('hackritual:signed-in', signedIn);
    };
  }, []);

  useEffect(() => {
    if (!open && !mobileOpen) return;
    function outside(e: Event) {
      if (!popRef.current?.contains(e.target as Node)) setOpen(false);
      if (!header.current?.contains(e.target as Node)) setMobileOpen(false);
    }
    function escape(e: KeyboardEvent) {
      if (e.key !== 'Escape') return;
      if (mobileOpen) mobileToggle.current?.focus();
      if (open) popRef.current?.querySelector('button')?.focus();
      setOpen(false);
      setMobileOpen(false);
    }
    window.addEventListener('pointerdown', outside);
    window.addEventListener('focusin', outside);
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('pointerdown', outside);
      window.removeEventListener('focusin', outside);
      window.removeEventListener('keydown', escape);
    };
  }, [open, mobileOpen]);

  async function signOut() {
    await api.logout();
    window.location.href = '/';
  }

  const rawHandle =
    me?.participant?.display_name ||
    me?.email?.split('@')[0] ||
    '';
  const handleBase =
    rawHandle.length > 12 ? rawHandle.slice(0, 11) + '…' : rawHandle;
  const isAdmin = me?.role === 'admin';

  return (
    <header ref={header} className="border-b border-rule">
      <div className="mx-auto w-full max-w-6xl flex items-center justify-between gap-4 px-6 py-4">
        <Link href="/" onClick={() => setMobileOpen(false)} className="group inline-flex items-center gap-2.5 no-underline">
          <span className="text-primary text-lg" aria-hidden>◆</span>
          <span className="font-display text-xl leading-none text-fg group-hover:text-primary transition-colors glow-rule">
            HackRitual
          </span>
          <span className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim ml-2">
            v0.1
          </span>
        </Link>

        <button
          ref={mobileToggle}
          type="button"
          className="lg:hidden inline-flex min-h-11 items-center gap-2 border border-rule px-3 font-mono text-xs uppercase tracking-widest text-fg hover:border-primary"
          aria-label="Event menu"
          aria-expanded={mobileOpen}
          aria-controls="event-menu"
          onClick={() => setMobileOpen((value) => !value)}
        >
          {mobileOpen ? 'close' : 'menu'}
          <span className="text-primary" aria-hidden>{mobileOpen ? '−' : '+'}</span>
        </button>

        <nav aria-label="Main" className="hidden lg:flex items-center gap-5 xl:gap-6 font-mono text-[0.78rem] uppercase tracking-wider min-w-0">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="text-fg-muted hover:text-fg transition-colors whitespace-nowrap hidden lg:inline"
            >
              {l.label}
            </Link>
          ))}
          {/* identity slot */}
          {me === undefined && (
            <span className="font-mono text-[0.7rem] text-fg-dim animate-pulse">
              …
            </span>
          )}

          {me === null && (
            <Link href="/signin/" className="btn btn-ghost !py-1.5 !px-3 !text-[0.7rem]">
              sign in
            </Link>
          )}

          {me && (
            <div ref={popRef} className="relative">
              <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                className="inline-flex items-center gap-1.5 border border-rule hover:border-primary transition-colors px-2 py-1 text-[0.7rem] tracking-wider whitespace-nowrap max-w-[14rem]"
                aria-label="Account"
                aria-controls="account-links"
                aria-expanded={open}
                title={me?.email}
              >
                {me.portrait?.url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={me.portrait.url}
                    alt=""
                    className="w-5 h-5 object-cover border border-rule"
                    style={{ imageRendering: 'pixelated' }}
                    aria-hidden
                  />
                ) : (
                  <span
                    className={isAdmin ? 'text-accent' : 'text-primary'}
                    aria-hidden
                  >
                    {isAdmin ? '✦' : '◆'}
                  </span>
                )}
                <span className="text-fg font-mono lowercase tracking-normal truncate">
                  {handleBase}
                </span>
                <span className="text-fg-dim" aria-hidden>
                  {open ? '▴' : '▾'}
                </span>
              </button>

              {open && (
                <div
                  id="account-links"
                  className="absolute right-0 top-full mt-2 w-64 ascii-frame z-50 animate-rise"
                >
                  <div className="px-4 py-3 border-b border-rule">
                    <p className="font-mono text-[0.78rem] text-fg truncate">
                      {me.email}
                    </p>
                    <p className="font-mono text-[0.66rem] uppercase tracking-widest text-fg-dim mt-0.5">
                      {isAdmin ? '✦ admin' : '◆ participant'}
                      {me.participant && (
                        <> · {me.participant.display_name}</>
                      )}
                    </p>
                  </div>
                  <ul className="py-1.5 font-mono text-[0.85rem]">
                    <li>
                      <Link
                        href="/overview/"
                        onClick={() => setOpen(false)}
                        className="block px-4 py-2 text-fg-muted hover:text-primary hover:bg-bg-elev transition-colors"
                      >
                        ▸ your overview
                      </Link>
                    </li>
                    <li>
                      <Link
                        href="/profile/"
                        onClick={() => setOpen(false)}
                        className="block px-4 py-2 text-fg-muted hover:text-primary hover:bg-bg-elev transition-colors"
                      >
                        ▸ profile &amp; privacy
                      </Link>
                    </li>
                    <li>
                      <Link
                        href="/profile/agents/"
                        onClick={() => setOpen(false)}
                        className="block px-4 py-2 text-fg-muted hover:text-primary hover:bg-bg-elev transition-colors"
                      >
                        ▸ your agents
                      </Link>
                    </li>
                    <li>
                      <Link
                        href="/projects/"
                        onClick={() => setOpen(false)}
                        className="block px-4 py-2 text-fg-muted hover:text-primary hover:bg-bg-elev transition-colors"
                      >
                        ▸ browse projects
                      </Link>
                    </li>
                    <li>
                      <Link
                        href="/projects/new/"
                        onClick={() => setOpen(false)}
                        className="block px-4 py-2 text-fg-muted hover:text-primary hover:bg-bg-elev transition-colors"
                      >
                        ◆ propose a project
                      </Link>
                    </li>
                    {isAdmin && (
                      <li>
                        <Link
                          href="/admin/"
                          onClick={() => setOpen(false)}
                          className="block px-4 py-2 text-accent hover:text-primary hover:bg-bg-elev transition-colors"
                        >
                          ✦ admin console
                        </Link>
                      </li>
                    )}
                  </ul>
                  <div className="border-t border-rule">
                    <button
                      type="button"
                      onClick={signOut}
                      className="w-full text-left px-4 py-2.5 font-mono text-[0.78rem] text-danger hover:bg-bg-elev transition-colors"
                    >
                      ✕ sign out
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </nav>
      </div>
      <nav
        id="event-menu"
        aria-label="Event menu"
        hidden={!mobileOpen}
        className="lg:hidden border-t border-rule bg-bg-elev px-6 py-3 font-mono text-[0.8rem]"
      >
        {mobileOpen && (
          <>
            <div className="grid grid-cols-2 gap-x-4 border-b border-rule pb-2">
              {[...LINKS, { href: '/pages/', label: 'event pages' }, { href: '/submissions/', label: 'submissions' }].map((l) => (
                <Link
                  key={l.href}
                  href={l.href}
                  className="flex items-center min-h-11 text-fg hover:text-primary"
                  onClick={() => setMobileOpen(false)}
                >
                  {l.label}
                </Link>
              ))}
            </div>
            <div className="flex items-center flex-wrap gap-x-5 pt-2 text-primary">
              {me ? (
                <>
                  <Link className="py-3" href="/profile/" onClick={() => setMobileOpen(false)}>profile</Link>
                  <Link className="py-3" href="/profile/agents/" onClick={() => setMobileOpen(false)}>agents</Link>
                  {isAdmin && <Link className="py-3" href="/admin/" onClick={() => setMobileOpen(false)}>admin console</Link>}
                  <button type="button" onClick={signOut} className="py-3 ml-auto text-danger">sign out</button>
                </>
              ) : me === null ? (
                <>
                  <Link className="py-3" href="/signin/" onClick={() => setMobileOpen(false)}>sign in</Link>
                  {can('register') && <Link className="py-3" href="/apply/" onClick={() => setMobileOpen(false)}>apply</Link>}
                </>
              ) : null}
            </div>
          </>
        )}
      </nav>
    </header>
  );
}
