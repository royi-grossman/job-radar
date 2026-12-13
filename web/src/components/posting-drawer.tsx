export interface PostingDrawerProps {
  /** The sheet is open while this is set. */
  postingId: number | undefined;
  /** The list's `as_of`, so the score matches its row. */
  asOf?: string;
  /** False while the list that supplies `asOf` is still loading. Defaults to true. */
  ready?: boolean;
  /** Escape or the close button. */
  onClose: () => void;
}

export function PostingDrawer(_props: PostingDrawerProps) {
  return null;
}
