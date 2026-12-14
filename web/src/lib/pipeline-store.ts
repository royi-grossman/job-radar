export const PIPELINE_STORAGE_KEY = "job-radar.pipeline";

export interface PipelineLocal {
  /** Card id to the stage it was moved to on this device. */
  moves: Record<string, string>;
  /** The Jerusalem day the sent list belongs to. */
  day: string;
  /** Cards marked as sent on that day. */
  sent: string[];
}

const EMPTY = (day: string): PipelineLocal => ({ moves: {}, day, sent: [] });

/** What this device remembers; a new day starts with no sent messages. Bad or missing data is ignored. */
export function loadPipelineLocal(
  today: string,
  storage?: Pick<Storage, "getItem">,
): PipelineLocal {
  try {
    const raw = (storage ?? window.localStorage).getItem(PIPELINE_STORAGE_KEY);
    if (raw === null) {
      return EMPTY(today);
    }
    const data: unknown = JSON.parse(raw);
    if (typeof data !== "object" || data === null) {
      return EMPTY(today);
    }
    const { moves, day, sent } = data as Partial<PipelineLocal>;
    const cleanMoves: Record<string, string> = {};
    if (typeof moves === "object" && moves !== null) {
      for (const [id, stage] of Object.entries(moves)) {
        if (typeof stage === "string") {
          cleanMoves[id] = stage;
        }
      }
    }
    const sameDay = day === today && Array.isArray(sent);
    return {
      moves: cleanMoves,
      day: today,
      sent: sameDay ? sent.filter((id): id is string => typeof id === "string") : [],
    };
  } catch {
    return EMPTY(today);
  }
}

/** Stores the local state; a storage that throws is ignored. */
export function savePipelineLocal(local: PipelineLocal, storage?: Pick<Storage, "setItem">): void {
  try {
    (storage ?? window.localStorage).setItem(PIPELINE_STORAGE_KEY, JSON.stringify(local));
  } catch {
    // Without storage the moves last until the page is reloaded.
  }
}
