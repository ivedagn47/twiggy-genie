import type { GenieEvent } from "./events";

/** Parse a text/event-stream body into events. Uses fetch's streamed body, not EventSource,
 * because the chat is a POST with a JSON body. Only the `data:` JSON is used: every payload
 * carries its own `type` (the `thread` event's is added from the event name). */
export async function* readSSE(body: ReadableStream<Uint8Array>): AsyncGenerator<GenieEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const ev = parseBlock(buffer.slice(0, end));
      buffer = buffer.slice(end + 2);
      if (ev) yield ev;
    }
  }
  const last = parseBlock(buffer);
  if (last) yield last;
}

export function parseBlock(block: string): GenieEvent | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
  }
  if (!data.length) return null;
  try {
    const payload = JSON.parse(data.join("\n"));
    return { type: name, ...payload } as GenieEvent;
  } catch {
    return null;
  }
}
