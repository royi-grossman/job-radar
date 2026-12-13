import { ApiError } from "../api/client";
import { t } from "../strings/t";
import { Button } from "./ui/button";

/** A failed load, with a way to try again. */
export function ErrorBanner({ error, onRetry }: { error: Error | null; onRetry: () => void }) {
  if (error === null) {
    return null;
  }
  const unreachable = error instanceof ApiError && (error.status === 0 || error.status >= 500);
  return (
    <div role="alert" className="flex items-center gap-3 rounded-md border border-destructive p-3">
      <span>{unreachable ? t("errors.unreachable") : t("errors.loadFailed")}</span>
      <Button variant="outline" size="sm" onClick={onRetry}>
        {t("common.retry")}
      </Button>
    </div>
  );
}
