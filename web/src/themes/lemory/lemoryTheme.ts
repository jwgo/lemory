/**
 * Lemory theme: a quiet, warm, paper-like surface with a lemon accent used
 * sparingly. Extends Astryx Stone (warm neutrals) and restates typography so
 * every component reads in Pretendard (bundled locally, never from a CDN).
 *
 * Contrast notes (asserted in src/lib/contrast.test.ts):
 * - lemon fill #F5C518 carries ink text #1F1A0A (~11:1) in both modes
 * - accent as text/icon/focus uses deep amber #7A5A00 on paper (~6:1) in
 *   light mode and the lemon itself on the dark surfaces (~10:1)
 */
import {defineTheme} from '@astryxdesign/core/theme';
import {stoneTheme} from '@astryxdesign/theme-stone';

export const colorModes = ['light', 'dark'] as const;

const SANS =
  '"Pretendard Variable", Pretendard, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", system-ui, sans-serif';
const MONO =
  'ui-monospace, "SF Mono", "Cascadia Mono", "D2Coding", Consolas, "Noto Sans Mono", monospace';

export const LEMON = '#F5C518';
export const INK = '#1F1A0A';
export const AMBER = '#7A5A00';

export const lemoryTheme = defineTheme({
  name: 'lemory',
  extends: stoneTheme,
  typography: {
    scale: {base: 15, ratio: 1.2},
    body: {family: 'Pretendard Variable', fallbacks: SANS},
    heading: {family: 'Pretendard Variable', fallbacks: SANS},
    code: {family: 'ui-monospace', fallbacks: MONO},
  },
  radius: {base: 4, multiplier: 1.5},
  motion: {tempo: 1, character: 'crisp'},
  tokens: {
    // accent: lemon fill, ink on it; deep amber when the accent is text
    '--color-accent': [LEMON, LEMON],
    '--color-on-accent': [INK, INK],
    '--color-accent-muted': ['#F5C51833', '#F5C51829'],
    '--color-text-accent': [AMBER, LEMON],
    '--color-icon-accent': [AMBER, LEMON],
    '--focus-outline-color': [AMBER, LEMON],

    // paper: warm off-white body, a lighter sheet for reading surfaces
    '--color-background-body': ['#F6F4EF', '#141311'],
    '--color-background-surface': ['#FFFDF9', '#1B1A17'],
    '--color-background-card': ['#FFFDF9', '#1F1E1B'],
    '--color-background-popover': ['#FFFFFF', '#262421'],
    '--color-background-muted': ['#EFECE4', '#24221F'],
    '--color-text-primary': ['#24211B', '#ECE8DF'],
    '--color-text-secondary': ['#655F54', '#A9A397'],
    '--color-icon-primary': ['#24211B', '#ECE8DF'],
    '--color-icon-secondary': ['#6E685D', '#A39D91'],
    '--color-border': ['#2A23140F', '#F4EEDF14'],
    '--color-border-emphasized': ['#D8D3C7', '#45413A'],
  },
});
