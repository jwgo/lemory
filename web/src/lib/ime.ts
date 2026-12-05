/**
 * IME safety for Korean input. While a Hangul syllable is being composed the
 * browser fires keydown with `isComposing` (and legacy keyCode 229); Enter,
 * arrows and shortcuts in that window belong to the IME, not to us.
 */
export interface KeyLike {
  key: string;
  code?: string;
  keyCode?: number;
  isComposing?: boolean;
  nativeEvent?: {isComposing?: boolean; keyCode?: number};
  metaKey?: boolean;
  ctrlKey?: boolean;
  altKey?: boolean;
  shiftKey?: boolean;
  target?: unknown;
}

export function isComposing(e: KeyLike): boolean {
  if (e.isComposing || e.nativeEvent?.isComposing) return true;
  const code = e.keyCode ?? e.nativeEvent?.keyCode;
  return code === 229 || e.key === 'Process';
}

/**
 * For a field whose Enter closes its dialog: cancel the key's default, so the
 * browser's follow-up keypress does not "click" the button that focus returns
 * to (which reopened the dialog it had just closed).
 */
export function holdEnter(e: KeyLike & {preventDefault: () => void}): void {
  if (e.key === 'Enter' && !isComposing(e)) e.preventDefault();
}

/** Enter that should submit: not composing, no Shift (Shift+Enter = newline). */
export function isSubmitEnter(e: KeyLike): boolean {
  return e.key === 'Enter' && !e.shiftKey && !isComposing(e);
}

/** True when keys typed here are text, so bare-letter shortcuts must not fire. */
export function isEditableTarget(t: unknown): boolean {
  if (!t || typeof t !== 'object') return false;
  const el = t as {tagName?: string; isContentEditable?: boolean; closest?: (s: string) => unknown};
  const tag = (el.tagName ?? '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (el.isContentEditable) return true;
  if (typeof el.closest === 'function' && el.closest('.cm-editor, [contenteditable="true"], [role="textbox"]')) return true;
  return false;
}

/**
 * The letter a bare shortcut means, independent of the active keyboard
 * layout: with the Hangul layout on, `j` arrives as key `ㅓ` but code `KeyJ`.
 */
export function shortcutLetter(e: KeyLike): string | null {
  if (e.code && /^Key[A-Z]$/.test(e.code)) return e.code.slice(3).toLowerCase();
  if (e.code && /^Digit[0-9]$/.test(e.code)) return e.code.slice(5);
  if (e.key.length === 1 && /[a-z0-9]/i.test(e.key)) return e.key.toLowerCase();
  return null;
}

/** A bare-key shortcut is allowed: no modifiers, not typing, not composing. */
export function isBareShortcut(e: KeyLike): boolean {
  return !e.metaKey && !e.ctrlKey && !e.altKey && !isComposing(e) && !isEditableTarget(e.target);
}

export const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const MOD = isMac ? '⌘' : 'Ctrl';

export function isMod(e: KeyLike): boolean {
  return Boolean(e.metaKey || e.ctrlKey);
}
