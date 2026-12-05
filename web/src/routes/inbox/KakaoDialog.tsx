/** KakaoTalk export import: options → dry-run preview → real import. */
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Selector} from '@astryxdesign/core/Selector';
import {Spinner} from '@astryxdesign/core/Spinner';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import {useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import type {KakaoImport} from '../../api/types';
import {NeedsServerUpdate, errorText} from '../../components/common';
import {fmtBytes, fmtNumber, formatDay} from '../../lib/dates';
import {decodeHead, extOf, kakaoRoom, kakaoSamples, MAX_IMPORT_BYTES, type KakaoSample} from './logic';

/** The dry-run/real response also carries these (not in the shared type yet). */
type KakaoResult = KakaoImport & {folder?: string; skipped?: number; unchanged?: number; format?: string};

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

function fileKey(f: File): string {
  return `${f.name}:${f.size}:${f.lastModified}`;
}

interface Head {
  key: string;
  room: string;
  samples: KakaoSample[];
}

export function KakaoDialog({
  isOpen,
  file,
  onOpenChange,
  onChooseFile,
  onImported,
  onImportAsDocument,
}: {
  isOpen: boolean;
  file: File | null;
  onOpenChange: (open: boolean) => void;
  /** A Kakao export was picked in the dialog's own file chooser. */
  onChooseFile: (f: File) => void;
  onImported: (r: KakaoResult) => void;
  /** The sniff was wrong: import this .txt as an ordinary document instead. */
  onImportAsDocument: (f: File) => void;
}) {
  const key = file ? fileKey(file) : '';
  // the chooser lives inside the modal: the page behind it is inert
  const input = useRef<HTMLInputElement>(null);
  const onPick = () => input.current?.click();
  const [head, setHead] = useState<Head | null>(null);
  const [room, setRoom] = useState('');
  const [me, setMe] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [importError, setImportError] = useState<unknown>(null);
  const tooBig = !!file && file.size > MAX_IMPORT_BYTES;

  // read the head once per file: room name from the header, sample messages
  useEffect(() => {
    if (!file) return;
    let alive = true;
    void file
      .slice(0, 256 * 1024)
      .arrayBuffer()
      .then((buf) => {
        if (!alive) return;
        const text = decodeHead(new Uint8Array(buf));
        const r = kakaoRoom(text, file.name);
        setHead({key: fileKey(file), room: r, samples: kakaoSamples(text, 4)});
        setRoom(r);
        setMe(null);
        setImportError(null);
      })
      .catch(() => {
        if (alive) setHead({key: fileKey(file), room: '', samples: []});
      });
    return () => {
      alive = false;
    };
  }, [file]);

  const ready = !!file && head?.key === key && !tooBig;
  const roomQ = useDebounced(room.trim(), 450);
  const preview = useQuery({
    queryKey: ['kakao-preview', key, roomQ],
    queryFn: () => api.importKakao(file as File, {room: roomQ || undefined, dry_run: true}) as Promise<KakaoResult>,
    enabled: isOpen && ready,
    retry: false,
    staleTime: Infinity,
    gcTime: 60_000,
    placeholderData: keepPreviousData,
  });
  const data = preview.data;
  const participants = data?.participants ?? [];
  const folder = data ? (data.folder ?? data.notes[0]?.path.replace(/\/[^/]*$/, '') ?? '') : '';

  const runImport = async () => {
    if (!file || !data || busy) return;
    setBusy(true);
    setImportError(null);
    try {
      const r = (await api.importKakao(file, {room: room.trim() || undefined, me: me ?? undefined, dry_run: false})) as KakaoResult;
      onImported(r);
    } catch (e) {
      setImportError(e);
    } finally {
      setBusy(false);
    }
  };

  const previewError = preview.isError ? preview.error : null;
  const notFound = previewError instanceof ApiError && previewError.status === 400;

  const content = !file ? (
    <div className="lm-inbox-kakao-pick">
      <Text color="secondary" display="block">
        카카오톡 채팅방 메뉴의 ‘대화 내용 내보내기’로 저장한 파일을 골라 주세요. 휴대폰(.txt)과 PC(.txt, .csv) 모두 가져올 수 있어요.
      </Text>
      <ul className="lm-inbox-kakao-tips lm-small lm-muted">
        <li>대화는 하루에 노트 하나로 나뉘어 ‘가져옴/카카오톡/방 이름’ 아래에 쌓여요.</li>
        <li>입장·퇴장 같은 안내와 삭제된 메시지는 빼고 가져와요.</li>
        <li>같은 대화를 다시 가져와도 겹치지 않아요. 직접 고친 날은 그대로 둬요.</li>
      </ul>
      <div>
        <Button label="파일 고르기" variant="primary" onClick={onPick} />
      </div>
    </div>
  ) : tooBig ? (
    <Banner status="error" title="파일이 너무 커요" description={`50MB까지 가져올 수 있어요. 이 파일은 ${fmtBytes(file.size)}예요.`} collapsible={false} />
  ) : (
    <div className="lm-inbox-kakao">
      <div className="lm-inbox-kakao-fields">
        <TextInput
          label="방 이름"
          value={room}
          onChange={setRoom}
          placeholder={data?.room || '카카오톡 대화'}
          description="노트가 들어갈 폴더 이름이 돼요"
        />
        <Selector
          label="내 이름"
          options={participants}
          value={me}
          onChange={setMe}
          hasClear
          placeholder={participants.length ? '고르지 않음' : '미리보기를 기다리는 중'}
          isDisabled={!participants.length}
          description="고르면 내 말은 ‘나’로 적어요"
        />
      </div>

      {previewError ? (
        previewError instanceof ApiError && previewError.unavailable ? (
          <NeedsServerUpdate feature="카카오톡 가져오기" compact />
        ) : (
          <Banner
            status={notFound ? 'warning' : 'error'}
            title={notFound ? '카카오톡 대화를 찾지 못했어요' : '미리보기를 만들지 못했어요'}
            description={errorText(previewError)}
            collapsible={false}
            endContent={
              <div className="lm-inbox-banner-actions">
                {notFound && extOf(file.name) === '.txt' ? <Button label="일반 문서로 가져오기" size="sm" onClick={() => onImportAsDocument(file)} /> : null}
                <Button label={notFound ? '다른 파일 고르기' : '다시 시도'} size="sm" variant="ghost" onClick={notFound ? onPick : () => void preview.refetch()} />
              </div>
            }
          />
        )
      ) : !data ? (
        <div className="lm-inbox-kakao-loading" aria-busy="true">
          <Spinner size="md" label="대화를 읽는 중이에요" />
        </div>
      ) : (
        <section className={`lm-inbox-kakao-preview${preview.isFetching ? ' is-stale' : ''}`} aria-label="가져오기 미리보기">
          <dl className="lm-kv">
            <dt>메시지</dt>
            <dd>{fmtNumber(data.messages)}개</dd>
            <dt>기간</dt>
            <dd>
              {data.date_from ? formatDay(data.date_from) : '—'}
              {data.date_to && data.date_to !== data.date_from ? ` – ${formatDay(data.date_to)}` : ''}
              <span className="lm-muted"> · {fmtNumber(data.days)}일</span>
            </dd>
            <dt>참여자</dt>
            <dd>
              {participants.slice(0, 6).join(', ')}
              {participants.length > 6 ? ` 외 ${participants.length - 6}명` : ''}
            </dd>
            <dt>저장 위치</dt>
            <dd className="lm-mono lm-inbox-path">{folder}/</dd>
          </dl>
          {head?.samples.length ? (
            <div className="lm-inbox-kakao-samples">
              <div className="lm-small lm-muted">처음 몇 마디</div>
              <ul>
                {head.samples.map((s, i) => (
                  <li key={i}>
                    <span className="lm-inbox-kakao-who">{me && s.speaker === me ? '나' : s.speaker}</span>
                    <span className="lm-inbox-kakao-said">{s.text}</span>
                    <span className="lm-small lm-muted">{s.when}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      )}

      {importError ? (
        <Banner
          status="error"
          title="가져오지 못했어요"
          description={importError instanceof ApiError && importError.status === 413 ? '파일이 너무 커요. 50MB까지 가져올 수 있어요.' : errorText(importError)}
          collapsible={false}
        />
      ) : null}
    </div>
  );

  return (
    <Dialog isOpen={isOpen} onOpenChange={(o) => !busy && onOpenChange(o)} width={600} purpose="form">
      <Layout
        height="auto"
        header={
          <DialogHeader
            title="카카오톡 대화 가져오기"
            subtitle={file ? `${file.name} · ${fmtBytes(file.size)}` : '내보낸 대화 파일을 노트로 바꿔요'}
            onOpenChange={busy ? undefined : onOpenChange}
          />
        }
        content={
          <LayoutContent>
            {content}
            <input
              ref={input}
              type="file"
              accept=".txt,.csv"
              hidden
              onChange={(e) => {
                const f = e.currentTarget.files?.[0];
                e.currentTarget.value = '';
                if (f) onChooseFile(f);
              }}
            />
          </LayoutContent>
        }
        footer={
          file && !tooBig ? (
            <LayoutFooter>
              <div className="lm-dialog-foot">
                <Button label="다른 파일" variant="ghost" isDisabled={busy} onClick={onPick} />
                <Button
                  label={data ? `${fmtNumber(data.days)}일치 가져오기` : '가져오기'}
                  variant="primary"
                  isLoading={busy}
                  isDisabled={!data || !!previewError || preview.isFetching || room.trim() !== roomQ}
                  onClick={() => void runImport()}
                />
              </div>
            </LayoutFooter>
          ) : undefined
        }
      />
    </Dialog>
  );
}

export type {KakaoResult};
