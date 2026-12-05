import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Heading} from '@astryxdesign/core/Heading';
import {Kbd} from '@astryxdesign/core/Kbd';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {Fragment} from 'react';
import {MOD} from '../lib/ime';

const GROUPS: Array<{title: string; rows: Array<[string, string]>}> = [
  {
    title: '어디서나',
    rows: [
      ['찾기 · 이동 · 동작', `${MOD} K`],
      ['빠른 기록', `${MOD} J`],
      ['묻기로 가기', '/'],
      ['화면 모드 바꾸기', `⇧ ${MOD} L`],
      ['단축키 보기', '?'],
    ],
  },
  {
    title: '이동',
    rows: [
      ['오늘', 'G T'],
      ['받은함', 'G I'],
      ['노트', 'G N'],
      ['묻기', 'G A'],
      ['복습', 'G R'],
      ['기억', 'G M'],
      ['그래프 · 설정', 'G G · G S'],
      ['메뉴 순서대로', 'Alt 1…8'],
    ],
  },
  {
    title: '노트',
    rows: [
      ['읽기 ⇄ 편집', 'E'],
      ['저장', `${MOD} S`],
      ['링크 자동완성', '[['],
      ['목록에서 위 · 아래', 'K · J'],
    ],
  },
  {
    title: '받은함 · 복습',
    rows: [
      ['다음 · 이전 항목', 'J · K'],
      ['제안대로 정리 · 승인 · 링크 넣기', 'A'],
      ['고쳐서 정리', 'E'],
      ['버리기 · 거절 · 확인함', 'X'],
      ['노트 열기', 'O'],
      ['답 보기 · 평가', 'Space · 1–4'],
    ],
  },
];

export function ShortcutSheet({isOpen, onOpenChange}: {isOpen: boolean; onOpenChange: (o: boolean) => void}) {
  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange} width={720}>
      <Layout
        height="auto"
        header={<DialogHeader title="단축키" subtitle="한글 입력 상태에서도 그대로 동작해요. 글자를 조합하는 중에는 단축키가 쉬어요." onOpenChange={onOpenChange} />}
        content={
          <LayoutContent>
            <div className="lm-shortcuts">
              {GROUPS.map((g) => (
                <section key={g.title}>
                  <Heading level={3}>{g.title}</Heading>
                  <dl>
                    {g.rows.map(([label, keys]) => (
                      <Fragment key={label}>
                        <dt>{label}</dt>
                        <dd>
                          <Kbd keys={keys} />
                        </dd>
                      </Fragment>
                    ))}
                  </dl>
                </section>
              ))}
            </div>
          </LayoutContent>
        }
      />
    </Dialog>
  );
}
