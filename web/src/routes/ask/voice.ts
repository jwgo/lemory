/**
 * Voice for 묻기: push-to-talk dictation (MediaRecorder → /api/assistant/stt)
 * and read-aloud (/api/assistant/tts → Audio). Both only appear when the
 * server says the local speech models are installed.
 */
import {useCallback, useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';

export const canRecord = () =>
  typeof navigator !== 'undefined' && Boolean(navigator.mediaDevices?.getUserMedia) && typeof MediaRecorder !== 'undefined';

export type RecState = 'idle' | 'recording' | 'transcribing';

const MAX_MS = 30_000;
const MIN_BYTES = 1600;

/** Dictation: start() opens the mic, stop() transcribes and hands the text over. */
export function useDictation(onText: (text: string) => void, onError: (msg: string) => void) {
  const [state, setState] = useState<RecState>('idle');
  const rec = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const cbs = useRef({onText, onError});
  useEffect(() => {
    cbs.current = {onText, onError};
  });

  const release = useCallback(() => {
    window.clearTimeout(timer.current);
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    rec.current = null;
  }, []);

  const stop = useCallback(() => {
    const r = rec.current;
    if (r && r.state !== 'inactive') r.stop();
  }, []);

  const start = useCallback(async () => {
    if (rec.current || !canRecord()) return;
    let s: MediaStream;
    try {
      s = await navigator.mediaDevices.getUserMedia({audio: true});
    } catch {
      cbs.current.onError('마이크를 쓸 수 없어요. 브라우저에서 마이크 권한을 허용해 주세요.');
      return;
    }
    stream.current = s;
    const chunks: Blob[] = [];
    const r = new MediaRecorder(s);
    rec.current = r;
    r.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    r.onstop = async () => {
      const type = r.mimeType || 'audio/webm';
      release();
      const blob = new Blob(chunks, {type});
      if (blob.size < MIN_BYTES) {
        setState('idle');
        return;
      }
      setState('transcribing');
      try {
        const {text} = await api.stt(blob);
        if (text?.trim()) cbs.current.onText(text.trim());
        else cbs.current.onError('알아들은 말이 없어요. 조금 더 크게 말해 보세요.');
      } catch (e) {
        cbs.current.onError(e instanceof ApiError && e.unavailable ? '이 서버에서는 음성 인식을 쓸 수 없어요.' : `음성을 글로 옮기지 못했어요: ${(e as Error).message}`);
      } finally {
        setState('idle');
      }
    };
    r.start();
    setState('recording');
    timer.current = window.setTimeout(stop, MAX_MS);
  }, [release, stop]);

  useEffect(
    () => () => {
      const r = rec.current;
      if (r) {
        r.onstop = null;
        if (r.state !== 'inactive') r.stop();
      }
      release();
    },
    [release],
  );

  return {state, start, stop};
}

/** Read-aloud: one answer at a time; calling speak() for the playing id stops it. */
export function useSpeaker(onError: (msg: string) => void) {
  const [playing, setPlaying] = useState<string | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const url = useRef<string | null>(null);
  const seq = useRef(0);
  const errRef = useRef(onError);
  useEffect(() => {
    errRef.current = onError;
  });

  const halt = useCallback(() => {
    seq.current++;
    audio.current?.pause();
    audio.current = null;
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = null;
    setPlaying(null);
    setLoading(null);
  }, []);

  const speak = useCallback(
    async (id: string, text: string, voice?: string) => {
      if (playing === id || loading === id) {
        halt();
        return;
      }
      halt();
      if (!text.trim()) return;
      const my = ++seq.current;
      setLoading(id);
      try {
        const blob = await api.tts(text.slice(0, 4000), voice);
        if (my !== seq.current) return;
        const u = URL.createObjectURL(blob);
        url.current = u;
        const a = new Audio(u);
        audio.current = a;
        a.onended = () => {
          if (my === seq.current) halt();
        };
        a.onerror = () => {
          if (my === seq.current) halt();
        };
        setLoading(null);
        setPlaying(id);
        await a.play();
      } catch (e) {
        if (my !== seq.current) return;
        halt();
        errRef.current(e instanceof ApiError && e.unavailable ? '이 서버에서는 읽어 주기를 쓸 수 없어요.' : `읽어 주지 못했어요: ${(e as Error).message}`);
      }
    },
    [halt, loading, playing],
  );

  useEffect(() => halt, [halt]);

  return {playing, loading, speak, stop: halt};
}
