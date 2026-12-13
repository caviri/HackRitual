'use client';

import { useEffect, useState } from 'react';
import { PageContent } from '../../components/page-content';
import { PageHeader } from '../../components/page-header';
import { api, ApiError, STATIC_DEMO, type PageDTO } from '../../lib/api';
import { CMS_PAGES } from '../../lib/mocks';

type Article = Pick<PageDTO, 'slug' | 'title' | 'content'>;

// FastAPI serves this one exported shell at /pages/{slug}/ after checking
// visibility. Plain anchors let every new slug reach that server route.
export default function PagesPage() {
  const [page, setPage] = useState<Article | null>();
  const [pages, setPages] = useState<Article[]>([]);
  const [problem, setProblem] = useState<'missing' | 'offline'>();

  useEffect(() => {
    const url = new URL(window.location.href);
    const slug = STATIC_DEMO ? url.searchParams.get('slug') : url.pathname.split('/')[2];
    if (STATIC_DEMO) {
      const articles = Object.values(CMS_PAGES).map((p) => ({ ...p, content: p.body.join('\n\n') }));
      const active = articles.find((p) => p.slug === slug);
      setPages(articles);
      setPage(active ?? null);
      if (slug && !active) setProblem('missing');
      return;
    }
    void api.pages().then((rows) => setPages(rows.filter((p) => p.visible)));
    if (!slug) {
      setPage(null);
      return;
    }
    void api.pageBySlug(slug).then((article) => {
      if (!article.visible) setProblem('missing');
      else setPage(article);
    }).catch((error) => setProblem(error instanceof ApiError && error.status === 404 ? 'missing' : 'offline'));
  }, []);

  if (problem) {
    return (
      <section className="mx-auto max-w-2xl px-6 py-24">
        <h1 className="font-display italic text-4xl mb-5">{problem === 'missing' ? 'Unknown page.' : 'Could not load the page.'}</h1>
        {problem === 'offline' && <button className="btn mr-3" onClick={() => location.reload()}>Retry</button>}
        <a href="/pages/" className="btn btn-ghost">all pages</a>
      </section>
    );
  }
  if (page === undefined) return <p className="p-10">Reading the page…</p>;

  return (
    <>
      <PageHeader
        prompt={page ? `ritual.page('${page.slug}')` : 'ritual.pages()'}
        title={page?.title ?? 'Event pages'}
        back="/"
        backLabel="back to circle"
      />
      <article className="mx-auto w-full max-w-2xl px-6 py-16">
        {page && <PageContent content={page.content} />}
        {!page && !pages.length && <p>No pages have been published.</p>}
        <nav className="mt-10 pt-6 border-t border-rule flex flex-wrap gap-3 font-mono text-[0.8rem]" aria-label="Event pages">
          {pages.filter((p) => p.slug !== page?.slug).map((p) => (
            <a key={p.slug} href={STATIC_DEMO ? `/pages/?slug=${p.slug}` : `/pages/${p.slug}/`} className="text-primary hover:underline">
              ▸ {p.title}
            </a>
          ))}
        </nav>
      </article>
    </>
  );
}
