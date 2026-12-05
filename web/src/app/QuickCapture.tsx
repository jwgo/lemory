import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {TextArea} from '@astryxdesign/core/TextArea';
import {Text} from '@astryxdesign/core/Text';
import {useQueryClient} from '@tanstack/react-query';
import {useState} from 'react';
import {ApiError, api} from '../api/client';
import {useNotify} from '../components/common';
import {toISODate} from '../lib/dates';
import {isComposing, isMod, MOD} from '../lib/ime';
import {href, navigate, noteHref} from './router';

const URL_ONLY = /^https?:\/\/\S+$/i;

/** Save to the inbox even on servers without /api/capture (plain note write). */
export async function captureText(text: string, source: 'quick' | 'voice' | 'web' = 'quick'): Promise<{path: string; title: string; fetched?: boolean}> {
  const t = text.trim();
  try {
    if (URL_ONLY.test(t)) return await api.capture({url: t, source: 'web'});
    return await api.capture({text: t, source});
  } catch (e) {
    if (!(e instanceof ApiError && e.unavailable)) throw e;
    const d = new Date();
    const stamp = `${toISODate(d)} ${String(d.getHours()).padStart(2, '0')}${String(d.getMinutes()).padStart(2, '0')}`;
    const firstLine = t.split('\n')[0].replace(/[\\/:*?"<>|#^[\]]/g, ' ').trim().slice(0, 40);
    const title = firstLine || `메모 ${stamp}`;
    const fm = `---\nstatus: inbox\ncaptured_at: ${Math.round(d.getTime() / 1000)}\nsource: ${URL_ONLY.test(t) ? 'web' : source}\n${URL_ONLY.test(t) ? `url: ${t}\n` : ''}---\n`;
    const r = await api.save(`받은함/${title}`, `${fm}${t}\n`);
    return {path: r.saved, title};
  }
}

export function QuickCapture({isOpen, onOpenChange}: {isOpen: boolean; onOpenChange: (o: boolean) => void}) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const notify = useNotify();
  const qc = useQueryClient();

  const submit = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    try {
      const r = await captureText(text);
      setText('');
      onOpenChange(false);
      qc.invalidateQueries({queryKey: ['inbox']});
      qc.invalidateQueries({queryKey: ['today']});
      qc.invalidateQueries({queryKey: ['notes']});
      notify.ok(
        URL_ONLY.test(text.trim()) && r.fetched === false ? '링크를 가져오지 못해 북마크로 받은함에 담았어요' : `받은함에 담았어요 · ${r.title}`,
        {label: '열기', run: () => navigate(noteHref(r.path))},
      );
    } catch (e) {
      notify.error(e, '기록하지 못했어요');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange} width={560} purpose="form">
      <Layout
        height="auto"
        header={<DialogHeader title="빠른 기록" subtitle="생각, 링크, 할 일 무엇이든. 받은함에 담아 두고 나중에 정리해요." onOpenChange={onOpenChange} />}
        content={
          <LayoutContent>
            <div
              onKeyDown={(e) => {
                // TextArea has no IME-aware submit; guard composition ourselves
                if (e.key === 'Enter' && isMod(e) && !isComposing(e)) {
                  e.preventDefault();
                  void submit();
                }
              }}
            >
              <TextArea
                label="기록할 내용"
                isLabelHidden
                value={text}
                onChange={setText}
                rows={5}
                hasAutoFocus
                placeholder="떠오른 생각이나 https:// 링크를 붙여 넣으세요"
              />
            </div>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <div className="lm-dialog-foot">
              <Text type="supporting" color="secondary">
                {MOD}+Enter로 저장 · <a href={href('inbox')} onClick={() => onOpenChange(false)}>받은함 열기</a>
              </Text>
              <Button label="받은함에 담기" variant="primary" isLoading={busy} isDisabled={!text.trim()} onClick={submit} />
            </div>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
