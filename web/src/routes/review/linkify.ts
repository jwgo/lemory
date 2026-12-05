/**
 * Turn the first plain mention of a note title into a [[wikilink]], keeping
 * every other byte of the file as it was (BOM, CRLF, frontmatter).
 *
 * Mentions inside frontmatter, fenced or inline code, existing links,
 * Markdown links, bare URLs, HTML tags and #tags are left alone. Matching is
 * case-insensitive like the server's mention detector; when the matched text
 * differs from the link target the link keeps the original words as an alias.
 */

export interface LinkifyResult {
  content: string;
  /** The text that was turned into a link, as it appeared in the note. */
  matched: string;
  /** The inserted link, e.g. `[[전세 보증보험]]` or `[[Lemory|lemory]]`. */
  link: string;
  /** Offset of the inserted link in the new content. */
  index: number;
}

const ASCII_WORD = /[A-Za-z0-9_]/;

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Character ranges [start, end) that must never be rewritten. */
export function protectedRanges(src: string): Array<[number, number]> {
  const out: Array<[number, number]> = [];
  // line table with exact offsets (works for \n and \r\n)
  const lines: Array<{start: number; end: number; text: string}> = [];
  {
    const re = /[^\n]*(\n|$)/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(src)) && m[0] !== '') {
      const start = m.index;
      const end = start + m[0].length;
      lines.push({start, end, text: m[0].replace(/\r?\n$/, '')});
      if (re.lastIndex >= src.length) break;
    }
  }

  let i = 0;
  // frontmatter: first line `---` (after an optional BOM) up to the closing fence
  if (lines.length && /^\uFEFF?---[ \t]*$/.test(lines[0].text)) {
    for (let j = 1; j < lines.length; j++) {
      if (/^(---|\.\.\.)[ \t]*$/.test(lines[j].text)) {
        out.push([0, lines[j].end]);
        i = j + 1;
        break;
      }
    }
  }

  // fenced code blocks
  let fence: {char: string; len: number; start: number} | null = null;
  for (; i < lines.length; i++) {
    const f = /^ {0,3}(`{3,}|~{3,})/.exec(lines[i].text);
    if (!f) continue;
    const char = f[1][0];
    const len = f[1].length;
    if (!fence) fence = {char, len, start: lines[i].start};
    else if (char === fence.char && len >= fence.len && /^ {0,3}(`{3,}|~{3,})[ \t]*$/.test(lines[i].text)) {
      out.push([fence.start, lines[i].end]);
      fence = null;
    }
  }
  if (fence) out.push([fence.start, src.length]);

  const inFence = (pos: number) => out.some(([s, e]) => pos >= s && pos < e);
  const inline: RegExp[] = [
    /(`+)[^`]*?\1/g, // inline code
    /!?\[\[[^\]\n]*\]\]/g, // wikilinks and embeds
    /!?\[[^\]\n]*\]\([^)\n]*\)/g, // Markdown links and images
    /<[^>\n]+>/g, // autolinks and HTML tags
    /\b[a-z][a-z0-9+.-]*:\/\/[^\s<>()]+/gi, // bare URLs
    /(^|[\s(（[])#[\p{L}\p{N}_][\p{L}\p{N}_/-]*/gu, // #tags
  ];
  for (const re of inline) {
    let m: RegExpExecArray | null;
    re.lastIndex = 0;
    while ((m = re.exec(src))) {
      if (m[0] === '') {
        re.lastIndex++;
        continue;
      }
      if (!inFence(m.index)) out.push([m.index, m.index + m[0].length]);
    }
  }
  return out;
}

/** Characters that may not appear in a wikilink target. */
export function safeLinkTarget(target: string): string {
  return target.replace(/[[\]|#^]/g, ' ').replace(/\s+/g, ' ').trim();
}

export function insertWikilink(src: string, title: string, target: string = title): LinkifyResult | null {
  const needle = title.trim();
  const tgt = safeLinkTarget(target) || safeLinkTarget(needle);
  if (!needle || !tgt) return null;
  const ranges = protectedRanges(src);
  const blocked = (s: number, e: number) => ranges.some(([a, b]) => s < b && e > a);
  const re = new RegExp(escapeRe(needle), 'giu');
  let m: RegExpExecArray | null;
  while ((m = re.exec(src))) {
    const s = m.index;
    const e = s + m[0].length;
    if (m[0] === '') {
      re.lastIndex++;
      continue;
    }
    if (blocked(s, e)) continue;
    // in Latin text the mention must be a whole word; Korean particles attach directly
    if (ASCII_WORD.test(needle[0]) && s > 0 && ASCII_WORD.test(src[s - 1])) continue;
    if (ASCII_WORD.test(needle[needle.length - 1]) && e < src.length && ASCII_WORD.test(src[e])) continue;
    const matched = m[0];
    const link = matched === tgt ? `[[${tgt}]]` : `[[${tgt}|${matched}]]`;
    return {content: src.slice(0, s) + link + src.slice(e), matched, link, index: s};
  }
  return null;
}
