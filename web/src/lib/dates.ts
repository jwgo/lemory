/** Korean date formatting. All server timestamps are epoch seconds. */

export const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'] as const;

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

/** Local calendar date as YYYY-MM-DD. */
export function toISODate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function todayISO(now: Date = new Date()): string {
  return toISODate(now);
}

/** Parse YYYY-MM-DD as a LOCAL date (Date('2026-12-04') would be UTC). */
export function parseISODate(s: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return Number.isNaN(d.getTime()) ? null : d;
}

export function addDays(iso: string, n: number): string {
  const d = parseISODate(iso) ?? new Date();
  d.setDate(d.getDate() + n);
  return toISODate(d);
}

/** '2026-12-04' → '12월 4일 (금)'; adds the year when it is not this year. */
export function formatDay(iso: string, now: Date = new Date()): string {
  const d = parseISODate(iso);
  if (!d) return iso;
  const base = `${d.getMonth() + 1}월 ${d.getDate()}일 (${WEEKDAYS[d.getDay()]})`;
  return d.getFullYear() === now.getFullYear() ? base : `${d.getFullYear()}년 ${base}`;
}

/** '2026-12-04' relative to today: 오늘 / 어제 / 내일 / null. */
export function dayLabel(iso: string, now: Date = new Date()): string | null {
  const t = todayISO(now);
  if (iso === t) return '오늘';
  if (iso === addDays(t, -1)) return '어제';
  if (iso === addDays(t, 1)) return '내일';
  return null;
}

/** Epoch seconds → '방금 전' / '3분 전' / '2시간 전' / '어제' / '5일 전' / '11월 2일'. */
export function relTime(ts: number | null | undefined, now: Date = new Date()): string {
  if (!ts || !Number.isFinite(ts) || ts <= 0) return '—';
  const diff = now.getTime() / 1000 - ts;
  if (diff < 0) {
    const ahead = -diff;
    if (ahead < 60) return '곧';
    if (ahead < 3600) return `${Math.round(ahead / 60)}분 후`;
    if (ahead < 86400) return `${Math.round(ahead / 3600)}시간 후`;
    return `${Math.round(ahead / 86400)}일 후`;
  }
  if (diff < 45) return '방금 전';
  if (diff < 3600) return `${Math.max(1, Math.round(diff / 60))}분 전`;
  if (diff < 86400) return `${Math.round(diff / 3600)}시간 전`;
  const d = new Date(ts * 1000);
  const days = Math.floor((startOfDay(now) - startOfDay(d)) / 86400000);
  if (days <= 1) return '어제';
  if (days < 7) return `${days}일 전`;
  if (days < 30) return `${Math.floor(days / 7)}주 전`;
  return d.getFullYear() === now.getFullYear()
    ? `${d.getMonth() + 1}월 ${d.getDate()}일`
    : `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일`;
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** Epoch seconds → '2026년 12월 4일 오후 3:05' for tooltips. */
export function absTime(ts: number | null | undefined): string {
  if (!ts) return '';
  return new Date(ts * 1000).toLocaleString('ko-KR', {
    year: 'numeric', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

/** Seconds → '3분' / '2시간 5분' / '1일 4시간'. */
export function duration(s: number): string {
  if (s < 60) return `${Math.round(s)}초`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}분`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}시간 ${m % 60}분`;
  return `${Math.floor(h / 24)}일 ${h % 24}시간`;
}

/** Interval days → '10분' (< 1 day) / '3일' / '5주' / '4개월'. */
export function intervalLabel(days: number): string {
  if (days < 1) return `${Math.max(1, Math.round(days * 1440))}분`;
  if (days < 14) return `${Math.round(days)}일`;
  if (days < 60) return `${Math.round(days / 7)}주`;
  return `${Math.round(days / 30)}개월`;
}

export function fmtNumber(n: number | null | undefined): string {
  return typeof n === 'number' ? n.toLocaleString('ko-KR') : '—';
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / 1024 / 1024).toFixed(1)} MB`;
}
