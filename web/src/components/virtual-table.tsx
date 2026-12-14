import { type ColumnDef, tableFeatures, useTable } from "@tanstack/react-table";
import { type Rect, useVirtualizer, type Virtualizer } from "@tanstack/react-virtual";
import { type ReactNode, useEffect, useMemo, useRef } from "react";

export interface Column<Row> {
  id: string;
  header: ReactNode;
  cell: (row: Row) => ReactNode;
  /** Set on the column the list is sorted by. */
  sorted?: "ascending" | "descending";
}

export interface VirtualTableProps<Row> {
  label: string;
  columns: readonly Column<Row>[];
  rows: Row[];
  rowId: (row: Row) => number;
  rowTestId: string;
  /** Data attribute that carries the row's id. */
  idAttribute: `data-${string}`;
  /** Makes rows open on click and Enter. */
  onOpen?: (id: number) => void;
  hasNextPage: boolean;
  /** True while any page is being fetched. */
  fetching: boolean;
  failed: boolean;
  fetchNextPage: () => void;
}

const ROW_HEIGHT = 44;
/** The next page is asked for when one of the last rows comes into view. */
const PREFETCH_ROWS = 10;
const features = tableFeatures({});

/** Reports the scroll box's outer size, now and whenever it changes. */
function observeBox(
  instance: Virtualizer<HTMLDivElement, Element>,
  report: (rect: Rect) => void,
): (() => void) | undefined {
  const box = instance.scrollElement;
  if (box === null) {
    return undefined;
  }
  const measure = () => report({ width: box.offsetWidth, height: box.offsetHeight });
  measure();
  const observer = new ResizeObserver(measure);
  observer.observe(box);
  return () => observer.disconnect();
}

/** A table that renders only the rows in view and loads the following page near the end. */
export function VirtualTable<Row extends object>(props: VirtualTableProps<Row>) {
  const { columns, rows, rowId, onOpen, hasNextPage, fetching, failed, fetchNextPage } = props;
  const scroll = useRef<HTMLDivElement>(null);
  const definitions = useMemo<ColumnDef<typeof features, Row>[]>(
    () => columns.map((column) => ({ id: column.id })),
    [columns],
  );
  const table = useTable({
    features,
    columns: definitions,
    data: rows,
    getRowId: (row: Row) => String(rowId(row)),
  });
  const model = table.getRowModel().rows;
  const virtualizer = useVirtualizer({
    count: model.length,
    getScrollElement: () => scroll.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 8,
    observeElementRect: observeBox,
  });
  const items = virtualizer.getVirtualItems();
  const last = items.at(-1)?.index ?? -1;

  useEffect(() => {
    if (hasNextPage && !fetching && !failed && last >= rows.length - PREFETCH_ROWS) {
      fetchNextPage();
    }
  }, [hasNextPage, fetching, failed, last, rows.length, fetchNextPage]);

  const before = items[0]?.start ?? 0;
  const after = virtualizer.getTotalSize() - (items.at(-1)?.end ?? 0);

  return (
    <div ref={scroll} data-testid="virtual-scroll" className="min-h-0 flex-1 overflow-auto">
      <table aria-label={props.label} className="w-full text-sm">
        <thead className="sticky top-0 z-10 bg-background/90 backdrop-blur">
          <tr>
            {columns.map((column) => (
              <th
                key={column.id}
                aria-sort={column.sorted}
                className="border-b px-3 py-2.5 text-start text-xs font-medium tracking-wide whitespace-nowrap text-muted-foreground uppercase"
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {before > 0 && (
            // biome-ignore lint/a11y/noAriaHiddenOnFocusable: an empty spacer, not focusable
            <tr aria-hidden="true">
              <td style={{ height: before }} />
            </tr>
          )}
          {items.map((item) => {
            const row = model[item.index];
            if (row === undefined) {
              return null;
            }
            const id = rowId(row.original);
            const identity = { [props.idAttribute]: id };
            return (
              <tr
                key={row.id}
                data-testid={props.rowTestId}
                {...identity}
                style={{ height: ROW_HEIGHT }}
                className={
                  onOpen
                    ? "cursor-pointer border-b outline-none transition-colors hover:bg-accent/70 focus-visible:bg-accent"
                    : "border-b"
                }
                tabIndex={onOpen ? 0 : undefined}
                onClick={onOpen && (() => onOpen(id))}
                onKeyDown={
                  onOpen &&
                  ((event) => {
                    if (event.key === "Enter") {
                      onOpen(id);
                    }
                  })
                }
              >
                {columns.map((column) => (
                  <td key={column.id} className="max-w-96 truncate px-3">
                    {column.cell(row.original)}
                  </td>
                ))}
              </tr>
            );
          })}
          {after > 0 && (
            // biome-ignore lint/a11y/noAriaHiddenOnFocusable: an empty spacer, not focusable
            <tr aria-hidden="true">
              <td style={{ height: after }} />
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
