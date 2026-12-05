import {describe, expect, it} from 'vitest';
import {frontmatterChips, frontmatterEnd, lemoryMarkdown} from './livePreview';

const names = (doc: string) => {
  const out: string[] = [];
  lemoryMarkdown.parser.parse(doc).iterate({enter: (n) => void out.push(n.name)});
  return out;
};

describe('frontmatter', () => {
  const FM = '---\ndate: 2026-12-04\ntags: [일지]\n---\n\n# 2026-12-04 (금)\n';

  it('parses a frontmatter block as frontmatter, never as a setext heading', () => {
    const n = names(FM);
    expect(n).toContain('Frontmatter');
    expect(n).not.toContain('SetextHeading2');
    expect(n).toContain('ATXHeading1');
  });

  it('keeps an unterminated block from swallowing the body while typing', () => {
    const n = names('---\ntitle: 새 노트\n\n본문 문단입니다.\n');
    expect(n).toContain('Frontmatter');
    expect(n).toContain('Paragraph');
  });

  it('only treats --- on the first line as frontmatter', () => {
    expect(names('본문\n\n---\n\n끝\n')).not.toContain('Frontmatter');
  });

  it('finds the end of a closed block', () => {
    expect(frontmatterEnd(FM)).toBe('---\ndate: 2026-12-04\ntags: [일지]\n---'.length);
    expect(frontmatterEnd('---\n---\n본문')).toBe(7);
    expect(frontmatterEnd('---\na: 1\n')).toBe(-1);
    expect(frontmatterEnd('# 제목\n---\n')).toBe(-1);
  });

  it('lists key/value chips, flattening lists', () => {
    expect(frontmatterChips('---\ndate: 2026-12-04\ntags: [일지, 회고]\ntitle: "계약 메모"\n---')).toEqual([
      ['date', '2026-12-04'],
      ['tags', '일지, 회고'],
      ['title', '계약 메모'],
    ]);
    expect(frontmatterChips('---\naliases:\n  - 하나\n  - 둘\n---')).toEqual([['aliases', '하나, 둘']]);
  });
});

describe('tasks', () => {
  it('marks task items so they can render as checkboxes', () => {
    expect(names('- [ ] \n- [x] 끝낸 일\n').filter((n) => n === 'TaskMarker')).toHaveLength(2);
  });
});
