"use client";

import { useEffect, useRef, useState } from "react";
import { MessageText } from "./message-text";

/** Reveal `target` progressively, a few characters per frame, catching up faster when far
 * behind. Real tokens arrive as they stream; this only smooths bursts and whole messages. */
export function useTypewriter(target: string, live: boolean): string {
  const [shown, setShown] = useState(0);
  const targetRef = useRef(target);
  useEffect(() => {
    targetRef.current = target;
  }, [target]);

  useEffect(() => {
    if (!live) return;
    let raf = 0;
    const tick = () => {
      setShown((n) => {
        const len = targetRef.current.length;
        if (n >= len) return n;
        return Math.min(len, n + Math.max(2, Math.ceil((len - n) / 14)));
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [live]);

  return live ? target.slice(0, shown) : target;
}

/** Markdown message text, typed out for replies streamed in this session. */
export function TypedText({ text, live }: { text: string; live: boolean }) {
  const shown = useTypewriter(text, live);
  return <MessageText text={shown} />;
}
