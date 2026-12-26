import { useCallback, useEffect, useRef, useState } from "react";

type Request<T> = (signal: AbortSignal) => Promise<T>;

/** Browsing starts immediately. A pasted claim or an AI summary runs only on request. */
export function useSourceRequest<T>(load?: Request<T>) {
  const [state, setState] = useState<{ pending: boolean; data?: T; error?: string }>({ pending: !!load });
  const active = useRef<AbortController | null>(null);
  const run = useCallback(async (request: Request<T>) => {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setState({ pending: true });
    try {
      const data = await request(controller.signal);
      if (!controller.signal.aborted) setState({ pending: false, data });
    } catch (cause) {
      if (!controller.signal.aborted) setState({ pending: false, error: cause instanceof Error ? cause.message : "Unable to run search." });
    }
  }, []);
  useEffect(() => {
    if (load) void run(load);
    return () => active.current?.abort();
  }, [load, run]);
  function clear() {
    active.current?.abort();
    setState({ pending: false });
  }
  return { ...state, run, clear };
}
