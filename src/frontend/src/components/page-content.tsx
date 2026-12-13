import type { ReactNode } from 'react';

// Accept ordinary web URLs and relative paths. Treat everything else as
// text. No authored text is parsed as HTML.
function allowedLink(url: string): boolean {
  if (/[\\\s\u0000-\u001f]/.test(url) || url.startsWith('//')) return false;
  if (!/^[a-z][a-z0-9+.-]*:/i.test(url)) return true;
  if (!/^https?:\/\//i.test(url)) return false;
  try {
    return !!new URL(url).hostname;
  } catch {
    return false;
  }
}

function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const tokens = /`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\[\]\n]+)\]\(([^)\s]+)\)/g;
  let offset = 0;
  for (const match of text.matchAll(tokens)) {
    const [source, code, strong, label, href] = match;
    const start = match.index!;
    parts.push(text.slice(offset, start));
    if (code) parts.push(<code key={start} className="text-warm font-mono text-[0.85em]">{code}</code>);
    else if (strong) parts.push(<strong key={start} className="text-primary">{strong}</strong>);
    else if (allowedLink(href)) {
      parts.push(<a key={start} className="text-primary underline" href={href}>{label}</a>);
    } else parts.push(source);
    offset = start + source.length;
  }
  parts.push(text.slice(offset));
  return parts;
}

/** Deliberately small Markdown subset for the static reader. */
export function PageContent({ content }: { content: string }) {
  const lines = content.split(/\r?\n/).map((line) => line.trim());
  const blocks: ReactNode[] = [];
  const heading = /^(#{1,3})\s+(.+)$/;
  const ordered = /^\d+\.\s+/;
  const unordered = /^[-*+]\s+/;
  let index = 0;
  while (index < lines.length) {
    const line = lines[index++];
    if (!line) continue;
    const key = index;
    const title = heading.exec(line);
    if (title) {
      const Heading = title[1].length === 1 ? 'h2' : title[1].length === 2 ? 'h3' : 'h4';
      blocks.push(<Heading key={key} className="font-display text-2xl italic">{inline(title[2])}</Heading>);
    } else if (ordered.test(line) || unordered.test(line)) {
      const numbered = ordered.test(line);
      const List = numbered ? 'ol' : 'ul';
      const marker = numbered ? ordered : unordered;
      const items = [line];
      while (index < lines.length && marker.test(lines[index])) items.push(lines[index++]);
      blocks.push(
        <List key={key} className={numbered ? 'list-decimal pl-6' : 'list-disc pl-6'}>
          {items.map((item, i) => <li key={i}>{inline(item.replace(marker, ''))}</li>)}
        </List>,
      );
    } else {
      const paragraph = [line];
      while (lines[index] && !heading.test(lines[index]) && !ordered.test(lines[index]) && !unordered.test(lines[index])) {
        paragraph.push(lines[index++]);
      }
      blocks.push(<p key={key} className="whitespace-pre-line">{inline(paragraph.join('\n'))}</p>);
    }
  }
  return <div className="space-y-5 leading-relaxed text-[1.05rem] break-words">{blocks}</div>;
}
