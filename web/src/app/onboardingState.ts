/** First-run flag and trigger, kept apart from the dialog so the dialog can load lazily. */
import {useSystem} from './server';

const DONE_KEY = 'lemory.onboarded';
export const isOnboarded = () => {
  try {
    return localStorage.getItem(DONE_KEY) === '1';
  } catch {
    return true;
  }
};
export const markOnboarded = () => {
  try {
    localStorage.setItem(DONE_KEY, '1');
  } catch {
    /* ignore */
  }
};

/** Should the first run open by itself? */
export function useShouldOnboard(): boolean {
  const sys = useSystem();
  const ob = sys.data?.onboarding;
  return Boolean(ob && (!ob.indexed_once || ob.vault_empty) && !isOnboarded());
}
