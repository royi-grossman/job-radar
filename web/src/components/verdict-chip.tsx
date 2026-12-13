export interface VerdictChipProps {
  verdict: string;
  /** True shows "Unclassified" instead of the verdict. */
  factsMissing: boolean;
  /** "none" adds "Needs a look". */
  method?: string | null;
}

export function VerdictChip(_props: VerdictChipProps) {
  return null;
}
