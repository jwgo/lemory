import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Selector} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useEffect, useMemo, useState} from 'react';
import {api} from '../api/client';
import {useNotify} from '../components/common';
import {holdEnter} from '../lib/ime';
import {dirname} from '../lib/obsidian';
import {navigate, noteHref, useRoute} from './router';

const ROOT = '__root__';

export function NewNoteDialog({isOpen, onOpenChange, initialTitle}: {isOpen: boolean; onOpenChange: (o: boolean) => void; initialTitle: string}) {
  const route = useRoute();
  const qc = useQueryClient();
  const notify = useNotify();
  const notes = useQuery({queryKey: ['notes'], queryFn: api.notes, enabled: isOpen});
  const [title, setTitle] = useState('');
  const [folder, setFolder] = useState(ROOT);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    setTitle(initialTitle);
    const fromRoute = route.name === 'notes' ? route.params.get('folder') ?? (route.rest ? dirname(route.rest) : '') : '';
    setFolder(fromRoute || ROOT);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  const folders = useMemo(() => {
    const set = new Set<string>();
    for (const n of notes.data ?? []) {
      const parts = n.path.split('/').slice(0, -1);
      for (let i = 1; i <= parts.length; i++) set.add(parts.slice(0, i).join('/'));
    }
    return [...set].sort((a, b) => a.localeCompare(b, 'ko'));
  }, [notes.data]);

  const clean = title.replace(/[\\:*?"<>|#^[\]]/g, ' ').replace(/\s+/g, ' ').trim();
  const create = async () => {
    if (!clean || busy) return;
    setBusy(true);
    try {
      const path = folder === ROOT ? clean : `${folder}/${clean}`;
      const exists = (notes.data ?? []).some((n) => n.path === `${path}.md`);
      if (exists) {
        notify.error('같은 이름의 노트가 이미 있어요');
        return;
      }
      const r = await api.save(path, `# ${clean}\n\n`);
      qc.invalidateQueries({queryKey: ['notes']});
      qc.invalidateQueries({queryKey: ['titles']});
      onOpenChange(false);
      navigate(noteHref(r.saved, 'edit'));
      notify.ok(`‘${clean}’ 노트를 만들었어요`);
    } catch (e) {
      notify.error(e, '노트를 만들지 못했어요');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange} width={480} purpose="form">
      <Layout
        height="auto"
        header={<DialogHeader title="새 노트" onOpenChange={onOpenChange} />}
        content={
          <LayoutContent>
            <div className="lm-form">
              <TextInput label="제목" value={title} onChange={setTitle} hasAutoFocus onEnter={create} onKeyDown={holdEnter} placeholder="예: 12월 회고" />
              <Selector
                label="폴더"
                value={folder}
                onChange={(v) => setFolder(v ?? ROOT)}
                hasSearch
                searchPlaceholder="폴더 찾기"
                options={[{value: ROOT, label: '볼트 맨 위'}, ...folders.map((f) => ({value: f, label: f}))]}
              />
            </div>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <div className="lm-dialog-foot">
              <span />
              <Button label="만들고 편집하기" variant="primary" isDisabled={!clean} isLoading={busy} onClick={create} />
            </div>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
