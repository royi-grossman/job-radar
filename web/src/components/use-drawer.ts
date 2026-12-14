import { useRouter } from "@tanstack/react-router";
import { useCallback, useEffect, useRef } from "react";

/**
 * Opens and closes the drawer through the URL. `setPosting` writes the `posting` search parameter.
 * Closing a drawer this screen opened goes back in history, so Back and Close agree.
 */
export function useDrawer(
  posting: number | undefined,
  setPosting: (posting: number | undefined, replace: boolean) => void,
) {
  const router = useRouter();
  const opened = useRef(false);
  useEffect(() => {
    if (posting === undefined) {
      opened.current = false;
    }
  }, [posting]);

  const open = useCallback(
    (id: number) => {
      opened.current = true;
      setPosting(id, false);
    },
    [setPosting],
  );
  const close = () => {
    if (opened.current) {
      router.history.back();
    } else {
      setPosting(undefined, true);
    }
  };
  /** Shows another posting in the open drawer without adding a history entry. */
  const replace = useCallback((id: number) => setPosting(id, true), [setPosting]);
  return { open, close, replace };
}
