/** Rename/move dialog and the save-view dialog. */
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Selector} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useEffect, useState} from 'react';
import {holdEnter} from '../../lib/ime';
import {basename, dirname} from '../../lib/obsidian';
import {cleanName} from './logic';

const ROOT = '__root__';
const NEW = '__new__';

export function MoveDialog({
  path,
  folders,
  focus,
  onClose,
  onSubmit,
}: {
  /** The note being renamed/moved; null = closed. */
  path: string | null;
  folders: string[];
  /** Which field gets focus: rename puts the title first, move the folder. */
  focus: 'title' | 'folder';
  onClose: () => void;
  onSubmit: (dst: string) => Promise<boolean>;
}) {
  const [title, setTitle] = useState('');
  const [folder, setFolder] = useState(ROOT);
  const [newFolder, setNewFolder] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!path) return;
    setTitle(basename(path));
    setFolder(dirname(path) || ROOT);
    setNewFolder('');
  }, [path]);

  const clean = cleanName(title);
  const target = folder === NEW ? newFolder.split('/').map(cleanName).filter(Boolean).join('/') : folder === ROOT ? '' : folder;
  const dst = target ? `${target}/${clean}` : clean;
  const unchanged = path !== null && `${dst}.md` === path;
  const valid = !!clean && (folder !== NEW || !!target) && !unchanged;

  const submit = async () => {
    if (!valid || busy) return;
    setBusy(true);
    const ok = await onSubmit(dst);
    setBusy(false);
    if (ok) onClose();
  };

  return (
    <Dialog isOpen={path !== null} onOpenChange={(o) => !o && onClose()} width={480} purpose="form">
      <Layout
        height="auto"
        header={<DialogHeader title={focus === 'folder' ? '다른 폴더로 옮기기' : '이름 바꾸기'} onOpenChange={(o) => !o && onClose()} />}
        content={
          <LayoutContent>
            <div className="lm-form">
              <TextInput label="제목" value={title} onChange={setTitle} hasAutoFocus={focus === 'title'} onEnter={submit} onKeyDown={holdEnter} description="파일 이름이 돼요. [[링크]]는 제목으로 이어지니 깨지지 않아요." />
              <Selector
                label="폴더"
                value={folder}
                onChange={(v) => setFolder(v ?? ROOT)}
                hasSearch
                searchPlaceholder="폴더 찾기"
                options={[{value: ROOT, label: '볼트 맨 위'}, ...folders.map((f) => ({value: f, label: f})), {type: 'divider' as const}, {value: NEW, label: '새 폴더 만들기…'}]}
              />
              {folder === NEW ? <TextInput label="새 폴더 이름" value={newFolder} onChange={setNewFolder} hasAutoFocus onEnter={submit} onKeyDown={holdEnter} placeholder="예: 프로젝트/2027" /> : null}
            </div>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <div className="lm-dialog-foot">
              <span className="lm-muted lm-small lm-mono">{valid ? `${dst}.md` : ''}</span>
              <Button label={focus === 'folder' ? '옮기기' : '바꾸기'} variant="primary" isDisabled={!valid} isLoading={busy} onClick={submit} />
            </div>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}

export function SaveViewDialog({isOpen, initial, onClose, onSave}: {isOpen: boolean; initial: string; onClose: () => void; onSave: (name: string) => void}) {
  const [name, setName] = useState(initial);
  useEffect(() => {
    if (isOpen) setName(initial);
  }, [isOpen, initial]);
  const submit = () => {
    if (!name.trim()) return;
    onSave(name.trim());
    onClose();
  };
  return (
    <Dialog isOpen={isOpen} onOpenChange={(o) => !o && onClose()} width={420} purpose="form">
      <Layout
        height="auto"
        header={<DialogHeader title="보기 저장" onOpenChange={(o) => !o && onClose()} />}
        content={
          <LayoutContent>
            <div className="lm-form">
              <TextInput label="이름" value={name} onChange={setName} hasAutoFocus onEnter={submit} onKeyDown={holdEnter} description="지금 고른 폴더·태그·거르기·정렬을 왼쪽 ‘저장한 보기’에 남겨요." />
            </div>
          </LayoutContent>
        }
        footer={
          <LayoutFooter>
            <div className="lm-dialog-foot">
              <span />
              <Button label="저장" variant="primary" isDisabled={!name.trim()} onClick={submit} />
            </div>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
