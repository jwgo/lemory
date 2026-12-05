/**
 * 오늘 (#/today?date=YYYY-MM-DD): the app's home. The day's note to write in,
 * a one-line capture, and a quiet briefing of what to pick up.
 */
import {Button} from '@astryxdesign/core/Button';
import {ButtonGroup} from '@astryxdesign/core/ButtonGroup';
import type {ISODateString} from '@astryxdesign/core/Calendar';
import {DateInput} from '@astryxdesign/core/DateInput';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {ChevronLeft, ChevronRight, Sprout} from 'lucide-react';
import {useState} from 'react';
import {api} from '../../api/client';
import {captureText} from '../../app/QuickCapture';
import {href, navigate, setParams, useRoute} from '../../app/router';
import {useIndexProgress, useSystem} from '../../app/server';
import {ui} from '../../app/ui';
import {CopyBlock} from '../../components/CopyBlock';
import {ErrorState, PageHeader, useNotify} from '../../components/common';
import {addDays, formatDay, todayISO} from '../../lib/dates';
import {isSubmitEnter, MOD} from '../../lib/ime';
import {Briefing} from './Briefing';
import {DailyEditor} from './DailyEditor';
import {dailyPathFromConfig, dateParamFor, dayEyebrow, isVaultEmpty, parseDateParam} from './logic';
import './today.css';

export default function TodayPage() {
  const route = useRoute();
  const date = parseDateParam(route.params.get('date'));
  const sys = useSystem();
  const progress = useIndexProgress();
  const today = useQuery({
    queryKey: ['today', date],
    queryFn: () => api.today(date),
    retry: 1,
    staleTime: 15_000,
  });

  const documents = today.data?.briefing.stats?.documents;
  const vaultEmpty = isVaultEmpty(sys.data?.onboarding, documents);
  // the editor must work even when the briefing route fails
  // /api/today can be slow while the vault is being indexed: the editor must not
  // wait for the briefing, so derive the daily path from the folder config meanwhile
  // (newer servers send the exact file-name pattern; an unknown one waits for /api/today)
  const dailyPath =
    today.data?.daily.path ??
    (sys.data?.folders ? dailyPathFromConfig(sys.data.folders, date, todayISO()) : null);
  // neither route can say where the note lives: say so instead of guessing a path
  const dailyUnknown = !dailyPath && today.isError && !sys.isPending;

  return (
    <div className="lm-page lm-today">
      <PageHeader eyebrow={dayEyebrow(date)} title={formatDay(date)} actions={<DateNav date={date} />} />

      {progress?.state === 'indexing' ? <IndexingNote message={progress.message} percent={progress.percent} /> : null}

      <div className={`lm-today-grid${vaultEmpty ? ' is-first-run' : ''}`}>
        <div className="lm-today-main">
          <CaptureLine />
          {dailyPath ? (
            <DailyEditor key={dailyPath} path={dailyPath} date={date} />
          ) : dailyUnknown ? (
            <ErrorState error={today.error} feature="이 날의 일지" compact onRetry={() => void today.refetch()} />
          ) : (
            <DailySkeleton />
          )}
        </div>
        <aside className="lm-today-rail" aria-label={vaultEmpty ? '시작하기' : '오늘의 브리핑'}>
          {vaultEmpty ? <Welcome /> : <Briefing today={today} dailyPath={dailyPath} />}
        </aside>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ header

function DateNav({date}: {date: string}) {
  const t = todayISO();
  const go = (iso: string) => setParams({date: dateParamFor(iso)});
  const prev = addDays(date, -1);
  const next = addDays(date, 1);
  return (
    <div className="lm-today-datenav">
      <ButtonGroup label="날짜 이동" size="sm">
        <Button
          label={date === t ? '어제' : '전날'}
          tooltip={formatDay(prev)}
          icon={<Icon icon={ChevronLeft} />}
          onClick={() => go(prev)}
        />
        <Button label="오늘" isDisabled={date === t} onClick={() => go(t)} />
        <Button
          label={date === t ? '내일' : '다음 날'}
          tooltip={formatDay(next)}
          endContent={<Icon icon={ChevronRight} />}
          onClick={() => go(next)}
        />
      </ButtonGroup>
      <DateInput
        label="날짜 고르기"
        isLabelHidden
        size="sm"
        value={date as ISODateString}
        onChange={(v) => {
          if (v) go(v);
        }}
        format={(iso) => formatDay(iso)}
        placeholder="날짜 고르기"
        width={176}
      />
    </div>
  );
}

function IndexingNote({message, percent}: {message: string | null; percent: number}) {
  const pct = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
  return (
    <div className="lm-today-indexing" role="status">
      <span className="lm-today-indexing-bar" aria-hidden="true">
        <span style={{width: `${pct}%`}} />
      </span>
      <span>
        노트를 읽는 중이에요{message ? ` · ${message}` : pct ? ` · ${Math.round(pct)}%` : ''}. 그동안에도 쓰고 기록할 수 있어요.
      </span>
    </div>
  );
}

function DailySkeleton() {
  return (
    <div className="lm-today-daily lm-today-daily-skeleton" aria-busy="true" aria-label="일지 불러오는 중">
      <span />
      <span />
      <span />
    </div>
  );
}

// ------------------------------------------------------------------ capture

/** One line straight into the inbox; Enter saves (never mid-composition). */
function CaptureLine() {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const notify = useNotify();
  const qc = useQueryClient();

  const submit = async () => {
    const t = text.trim();
    if (!t || busy) return;
    setBusy(true);
    try {
      const r = await captureText(t, 'quick');
      setText('');
      void qc.invalidateQueries({queryKey: ['inbox']});
      void qc.invalidateQueries({queryKey: ['today']});
      void qc.invalidateQueries({queryKey: ['notes']});
      void qc.invalidateQueries({queryKey: ['system']});
      notify.ok(r.fetched === false ? '링크를 가져오지 못해 북마크로 받은함에 담았어요' : `받은함에 담았어요 · ${r.title}`, {
        label: '받은함 보기',
        run: () => navigate(href('inbox')),
      });
    } catch (e) {
      notify.error(e, '기록하지 못했어요');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="lm-today-capture">
      <div className="lm-today-capture-row">
        <TextInput
          label="빠른 기록"
          isLabelHidden
          value={text}
          onChange={setText}
          placeholder="떠오른 생각이나 링크를 한 줄로 · Enter로 받은함에 담아요"
          enterKeyHint="send"
          isLoading={busy}
          width="100%"
          containerClassName="lm-today-capture-input"
          onKeyDown={(e) => {
            if (isSubmitEnter(e)) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        <Button label="담기" variant="secondary" isDisabled={!text.trim()} isLoading={busy} onClick={() => void submit()} />
      </div>
      <p className="lm-today-capture-hint lm-small lm-muted">
        어디서든 {MOD}+J로 길게 적을 수 있어요 · <a href={href('inbox')}>받은함</a>
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ first run

function Welcome() {
  return (
    <div className="lm-today-welcome">
      <EmptyState
        icon={<Icon icon={Sprout} size="lg" />}
        title="Lemory에 오신 걸 환영해요"
        description="아직 볼트가 비어 있어요. 가지고 있던 기록을 가져오거나, 오늘 일지에 첫 줄을 적어 보세요."
        headingLevel={2}
        isCompact
        actions={
          <>
            <Button
              label="카카오톡 대화 가져오기"
              variant="primary"
              onClick={() => navigate(href('inbox', undefined, {import: 'kakao'}))}
            />
            <Button label="HWP·HWPX 가져오기" onClick={() => navigate(href('inbox', undefined, {import: 'file'}))} />
            <Button label="처음 시작 안내 다시 보기" variant="ghost" onClick={() => ui.open('onboarding')} />
          </>
        }
      />
      <div className="lm-today-welcome-vault">
        <p className="lm-small">
          이미 Obsidian 볼트가 있다면 그 폴더를 그대로 열 수 있어요. 파일은 옮기지 않고 제자리에서 읽어요.
        </p>
        <CopyBlock label="기존 볼트로 시작하기" text='lemory serve --vault "<볼트 경로>"' />
      </div>
    </div>
  );
}
