import {describe, expect, it} from 'vitest';
import {
  buildFileRequest,
  cleanFolder,
  decodeHead,
  folderOptions,
  importErrorText,
  initialDraft,
  isKakaoExport,
  itemKey,
  kakaoRoom,
  kakaoSamples,
  needsSniff,
  parseTagInput,
  routeFile,
  sourceLabel,
  suggestOf,
  targetPath,
  trashName,
  type Draft,
} from './logic';

const ANDROID = `테스트방 3 님과 카카오톡 대화
저장한 날짜 : 2026년 11월 30일 오후 9:12

2026년 11월 28일 토요일
2026년 11월 28일 오후 2:14, 김민수 : 내일 회의 몇 시였지?
2026년 11월 28일 오후 2:15, 이지은 : 오전 10시요
2026년 11월 28일 오후 2:16, 김민수님이 박서준님을 초대했습니다.
2026년 11월 29일 오전 9:01, 박서준 : 자료 공유드려요
여러 줄 메시지입니다`;

// iOS export: no "님과" header line, dotted dates
const IOS = `Talk_2026.11.30 21:12-1.txt
저장한 날짜 : 2026. 11. 30. 오후 9:12

2026. 11. 28. 오후 2:14, 김민수 : 내일 회의 몇 시였지?
2026. 11. 28. 오후 2:15, 이지은 : 오전 10시요`;

// iOS without any header at all
const IOS_BARE = `2026. 11. 28. 14:14, 김민수 : 내일 회의 몇 시였지?
2026. 11. 28. 14:15, 이지은 : 삭제된 메시지입니다
2026. 11. 28. 14:16, 이지은 : 10시요`;

const PC_TXT = `김민수 님과 카카오톡 대화
저장한 날짜 : 2026-11-30 21:12:00

--------------- 2026년 11월 28일 토요일 ---------------
[김민수] [오후 2:14] 내일 회의 몇 시였지?
[나] [오후 2:15] 오전 10시요`;

const PC_TXT_NOHEAD = `--------------- 2026년 11월 28일 토요일 ---------------
[김민수] [오후 2:14] 내일 회의 몇 시였지?`;

const PC_CSV = `Date,User,Message
2026-11-28 14:14:00,"김민수","내일 회의, 몇 시였지?"
2026-11-28 14:15:00,"이지은","오전 10시요"`;

describe('isKakaoExport', () => {
  it('accepts mobile (Android, iOS) and PC (txt, csv) exports', () => {
    expect(isKakaoExport(ANDROID)).toBe(true);
    expect(isKakaoExport(IOS)).toBe(true);
    expect(isKakaoExport(IOS_BARE)).toBe(true);
    expect(isKakaoExport(PC_TXT)).toBe(true);
    expect(isKakaoExport(PC_TXT_NOHEAD)).toBe(true);
    expect(isKakaoExport(PC_CSV)).toBe(true);
    expect(isKakaoExport('﻿' + ANDROID.replace(/\n/g, '\r\n'))).toBe(true);
  });

  it('rejects ordinary notes', () => {
    expect(isKakaoExport('')).toBe(false);
    expect(isKakaoExport('# 회의록\n\n---\n\n오늘 할 일\n- [ ] 보고서')).toBe(false);
    expect(isKakaoExport('---\ntitle: 메모\n---\n본문')).toBe(false);
    // a date line with no time or speaker
    expect(isKakaoExport('2026년 11월 28일 토요일\n오늘은 비가 왔다.\n2026년 11월 29일 일요일\n맑음')).toBe(false);
    // a heading that merely mentions KakaoTalk
    expect(isKakaoExport('# 카카오톡 대화\n카카오톡에서 대화를 내보내는 법 정리')).toBe(false);
    // one chat-looking line is not enough
    expect(isKakaoExport('메모\n2026. 11. 28. 오후 2:14, 김민수 : 안녕')).toBe(false);
    expect(isKakaoExport('id,name,price\n1,사과,1000')).toBe(false);
  });
});

describe('kakaoRoom', () => {
  it('reads the header and strips the Android member count', () => {
    expect(kakaoRoom(ANDROID)).toBe('테스트방');
    expect(kakaoRoom(PC_TXT)).toBe('김민수');
  });
  it('falls back to the PC file name, else empty', () => {
    expect(kakaoRoom(PC_CSV, 'KakaoTalk_Chat_독서모임_2026-11-30-21-12-00.csv')).toBe('독서모임');
    expect(kakaoRoom(IOS, 'Talk_2026.11.30.txt')).toBe('');
  });
});

describe('kakaoSamples', () => {
  it('pulls the first real messages from every format', () => {
    expect(kakaoSamples(ANDROID, 2)).toEqual([
      {when: '2026년 11월 28일 오후 2:14', speaker: '김민수', text: '내일 회의 몇 시였지?'},
      {when: '2026년 11월 28일 오후 2:15', speaker: '이지은', text: '오전 10시요'},
    ]);
    expect(kakaoSamples(ANDROID, 9).map((s) => s.speaker)).toEqual(['김민수', '이지은', '박서준']);
    expect(kakaoSamples(IOS_BARE).map((s) => s.text)).toEqual(['내일 회의 몇 시였지?', '10시요']);
    expect(kakaoSamples(PC_TXT)[1]).toEqual({when: '2026년 11월 28일 오후 2:15', speaker: '나', text: '오전 10시요'});
    expect(kakaoSamples(PC_CSV)[0]).toEqual({when: '2026-11-28 14:14', speaker: '김민수', text: '내일 회의, 몇 시였지?'});
  });
});

describe('decodeHead', () => {
  const utf8 = new TextEncoder().encode(ANDROID);
  it('decodes UTF-8 with and without BOM, even when the slice cuts a character', () => {
    expect(decodeHead(utf8)).toBe(ANDROID);
    expect(decodeHead(new Uint8Array([0xef, 0xbb, 0xbf, ...utf8]))).toBe(ANDROID);
    const cut = decodeHead(utf8.subarray(0, utf8.length - 1));
    expect(isKakaoExport(cut)).toBe(true);
  });
  it('decodes UTF-16 LE (BOM and BOM-less)', () => {
    const le = new Uint8Array(ANDROID.length * 2);
    for (let i = 0; i < ANDROID.length; i++) {
      le[i * 2] = ANDROID.charCodeAt(i) & 0xff;
      le[i * 2 + 1] = ANDROID.charCodeAt(i) >> 8;
    }
    expect(decodeHead(new Uint8Array([0xff, 0xfe, ...le]))).toBe(ANDROID);
    expect(decodeHead(le)).toBe(ANDROID);
  });
  it('falls back to CP949', () => {
    // "카카오톡 대화" in CP949
    const cp949 = new Uint8Array([0xc4, 0xab, 0xc4, 0xab, 0xbf, 0xc0, 0xc5, 0xe5, 0x20, 0xb4, 0xeb, 0xc8, 0xad]);
    expect(decodeHead(cp949)).toBe('카카오톡 대화');
  });
});

describe('routeFile', () => {
  it('routes by content and extension', () => {
    expect(needsSniff('a.TXT')).toBe(true);
    expect(needsSniff('a.md')).toBe(false);
    expect(routeFile('KakaoTalkChats.txt', ANDROID)).toBe('kakao');
    expect(routeFile('chat.csv', PC_CSV)).toBe('kakao');
    expect(routeFile('메모.txt', '그냥 메모')).toBe('file');
    expect(routeFile('표.csv', 'a,b\n1,2')).toBe('unsupported');
    expect(routeFile('보고서.hwpx', null)).toBe('file');
    expect(routeFile('보고서.HWP', null)).toBe('file');
    expect(routeFile('노트.md', null)).toBe('file');
    expect(routeFile('사진.png', null)).toBe('unsupported');
    expect(routeFile('README', null)).toBe('unsupported');
  });
  it('explains import failures in Korean', () => {
    expect(importErrorText('a.hwp', 415, 'x')).toContain('HWPX로 저장');
    expect(importErrorText('a.hwpx', 400, 'ZIP 아님')).toContain('ZIP 아님');
    expect(importErrorText('a.txt', 413, '')).toContain('50MB');
  });
});

const ITEM = {
  path: '받은함/전세 관련 메모.md',
  title: '전세 관련 메모',
  suggest: {
    folder: '법',
    tags: ['#전세', '부동산 계약'],
    links: [
      {path: '법/전세 보증보험.md', title: '전세 보증보험', score: 0.71},
      {path: '법/민법 전세권.md', title: '민법 전세권', score: 0.69},
      {path: '법/a.md', title: 'a', score: 0.68},
      {path: '법/b.md', title: 'b', score: 0.67},
      {path: '게임/앱솔.md', title: '앱솔', score: 0.55},
    ],
    duplicates: [],
  },
};

describe('drafts and the file request', () => {
  it('seeds a draft from the suggestion (strong links only, at most 3)', () => {
    const d = initialDraft(ITEM);
    expect(d).toEqual({title: '전세 관련 메모', folder: '법', tags: ['전세', '부동산-계약'], links: ['법/전세 보증보험.md', '법/민법 전세권.md', '법/a.md']});
  });

  it('tolerates a missing suggest block', () => {
    expect(suggestOf({suggest: undefined as never})).toEqual({folder: null, tags: [], links: [], duplicates: []});
    expect(initialDraft({title: 't', suggest: null as never}).folder).toBeNull();
  });

  it('builds the body, sending the title only when changed', () => {
    const d = initialDraft(ITEM);
    const r = buildFileRequest(ITEM, d, '받은함');
    expect(r).toEqual({
      ok: true,
      body: {path: ITEM.path, folder: '법', tags: ['전세', '부동산-계약'], links: ['법/전세 보증보험.md', '법/민법 전세권.md', '법/a.md']},
    });
    const r2 = buildFileRequest(ITEM, {...d, title: ' 전세 메모 ', folder: '/법/계약/ ', tags: [], links: []}, '받은함');
    expect(r2).toEqual({ok: true, body: {path: ITEM.path, folder: '법/계약', title: '전세 메모'}});
  });

  it('refuses a missing folder, the inbox itself, or an empty title', () => {
    const d: Draft = {title: 'x', folder: null, tags: [], links: []};
    expect(buildFileRequest(ITEM, d, '받은함')).toMatchObject({ok: false, reason: 'folder'});
    expect(buildFileRequest(ITEM, {...d, folder: '받은함/sub'}, '받은함')).toMatchObject({ok: false, reason: 'inbox'});
    expect(buildFileRequest(ITEM, {...d, folder: '법', title: '  '}, '받은함')).toMatchObject({ok: false, reason: 'title'});
    // '' = the vault root is a deliberate choice
    expect(buildFileRequest(ITEM, {...d, folder: ''}, '받은함')).toEqual({ok: true, body: {path: ITEM.path, folder: '', title: 'x'}});
  });

  it('shows where the note lands', () => {
    expect(targetPath(ITEM, initialDraft(ITEM))).toBe('법/전세 관련 메모.md');
    expect(targetPath(ITEM, {title: '', folder: '', tags: [], links: []})).toBe('전세 관련 메모.md');
    expect(targetPath(ITEM, {title: 'a', folder: null, tags: [], links: []})).toBeNull();
  });

  it('parses typed tags', () => {
    expect(parseTagInput('#법, 전세  #법 a/b')).toEqual(['법', '전세', 'a/b']);
  });
});

describe('folders and helpers', () => {
  it('lists folders with ancestors, minus the inbox and dot-folders', () => {
    const f = folderOptions(['법/민법/전세권.md', '일지/2026-12-01.md', '받은함/x.md', '받은함/첨부/y.md', '.trash/z.md', 'root.md'], '받은함', ['새 폴더/', null]);
    expect(f).toEqual(['법', '법/민법', '새 폴더', '일지']);
  });
  it('cleans folders and trash names', () => {
    expect(cleanFolder(' /법\\민법/ ')).toBe('법/민법');
    expect(trashName('.trash/인박스 메모.md')).toBe('인박스 메모.md');
    expect(trashName('.trash\\a.md')).toBe('a.md');
  });
  it('keys items by path and capture time (inbox paths get reused)', () => {
    expect(itemKey({path: '받은함/a.md', captured_at: 1})).not.toBe(itemKey({path: '받은함/a.md', captured_at: 2}));
  });
  it('labels sources, with a fallback', () => {
    expect(sourceLabel('web')).toBe('웹');
    expect(sourceLabel(null)).toBe('기록');
    expect(sourceLabel('weird')).toBe('기록');
  });
});
