/**
 * Server-sent-events frame parser for fetch() + ReadableStream (EventSource
 * cannot POST). Frames are separated by a blank line; `data:` lines of one
 * frame are joined with '\n'; comment lines (`: ping`) are ignored.
 */
export class SSEParser {
  private buf = '';

  /** Feed decoded text; returns the data payloads of every complete frame. */
  push(chunk: string): string[] {
    this.buf += chunk.replace(/\r\n?/g, '\n');
    const out: string[] = [];
    let idx: number;
    while ((idx = this.buf.indexOf('\n\n')) !== -1) {
      const frame = this.buf.slice(0, idx);
      this.buf = this.buf.slice(idx + 2);
      const data = parseFrame(frame);
      if (data !== null) out.push(data);
    }
    return out;
  }

  /** Flush a trailing frame that ended without the blank line. */
  end(): string[] {
    const rest = this.buf;
    this.buf = '';
    const data = rest.trim() ? parseFrame(rest) : null;
    return data !== null ? [data] : [];
  }
}

function parseFrame(frame: string): string | null {
  const lines: string[] = [];
  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue;
    if (line.startsWith('data:')) lines.push(line.slice(line.startsWith('data: ') ? 6 : 5));
  }
  return lines.length ? lines.join('\n') : null;
}

/** Parse JSON frames, skipping any that do not decode. */
export function parseJSONFrames<T>(payloads: string[]): T[] {
  const out: T[] = [];
  for (const p of payloads) {
    try {
      out.push(JSON.parse(p) as T);
    } catch {
      /* a malformed frame is dropped, the stream goes on */
    }
  }
  return out;
}

/**
 * Read an SSE response body to completion, calling onFrame for each JSON
 * frame. Resolves when the stream ends; rejects on network errors (an
 * AbortError when the signal fires).
 */
export async function readSSE<T>(res: Response, onFrame: (frame: T) => void): Promise<void> {
  if (!res.body) throw new Error('스트림을 열 수 없습니다');
  const reader = res.body.getReader();
  const dec = new TextDecoder('utf-8');
  const parser = new SSEParser();
  for (;;) {
    const {value, done} = await reader.read();
    if (done) break;
    for (const f of parseJSONFrames<T>(parser.push(dec.decode(value, {stream: true})))) onFrame(f);
  }
  for (const f of parseJSONFrames<T>(parser.end())) onFrame(f);
}
