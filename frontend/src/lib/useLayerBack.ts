import { useEffect, useRef } from "react";

// Same-URL entries let mobile Back close the topmost layer before leaving the page.
// Defer the push one microtask so StrictMode's probe never adds a history entry.
let nextId = 0;
export function useLayerBack(open: boolean, onBack: () => void) {
  const callback = useRef(onBack);
  callback.current = onBack;
  useEffect(() => {
    if (!open) return;
    const token = ++nextId;
    let disposed = false;
    let ownsEntry = false;
    const previous = history.state?.offerLayer;
    const onPop = (event: PopStateEvent) => {
      if (ownsEntry && event.state?.offerLayer === previous) {
        ownsEntry = false;
        callback.current();
      }
    };
    queueMicrotask(() => {
      if (disposed) return;
      history.pushState({ ...history.state, offerLayer: token }, "");
      ownsEntry = true;
      window.addEventListener("popstate", onPop);
    });
    return () => {
      disposed = true;
      window.removeEventListener("popstate", onPop);
      if (ownsEntry && history.state?.offerLayer === token) history.back();
    };
  }, [open]);
}
