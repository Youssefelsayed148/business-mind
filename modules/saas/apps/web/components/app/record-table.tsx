"use client";

import { ChevronRight } from "lucide-react";
import { useRouter } from "next/navigation";
import type { MouseEvent, ReactNode } from "react";
import { cn } from "cn";

import { InitialAvatar } from "@/components/app/initial-avatar";
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

const HEAD = "px-3 text-xs uppercase tracking-wide text-muted-foreground";

/** Look of the link or button that names a row, matching the Contacts tab. */
export const RECORD_TITLE =
  "max-w-full truncate font-medium text-foreground no-underline group-hover:text-[var(--accent)]";

export type RecordColumn<Row> = {
  key: string;
  header: string;
  cell: (row: Row) => ReactNode;
  /** Classes of the header and its cells, e.g. "hidden md:table-cell". */
  className?: string;
};

/** First cell of a row: round initial, the name, and the lines a narrow screen keeps. */
export function RecordName({
  name,
  title,
  details,
}: {
  name: string;
  title: ReactNode;
  details?: ReactNode;
}) {
  return (
    <span className="flex items-center gap-3">
      <InitialAvatar name={name} />
      <span className="flex min-w-0 flex-col items-start gap-0.5">
        {title}
        {details && <span data-stack-dup="">{details}</span>}
      </span>
    </span>
  );
}

/**
 * Lists in the style of the Contacts tab. The first column names the row. With `rowHref`
 * or `onOpen` the whole row opens it, and the name stays a real link or button for
 * keyboard and screen readers.
 */
export function RecordTable<Row>({
  caption,
  columns,
  rows,
  rowKey,
  rowHref,
  onOpen,
}: {
  caption: string;
  columns: RecordColumn<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  rowHref?: (row: Row) => string;
  onOpen?: (row: Row) => void;
}) {
  const router = useRouter();
  const clickable = Boolean(rowHref || onOpen);

  function openRow(event: MouseEvent, row: Row) {
    const target = event.target as HTMLElement;
    // Clicks inside a dialog a cell opened bubble here through React, not the DOM.
    if (!event.currentTarget.contains(target)) return;
    if (target.closest("a,button")) return;
    if (window.getSelection()?.toString()) return;
    if (rowHref) router.push(rowHref(row));
    else onOpen?.(row);
  }

  return (
    <Table>
      <TableCaption className="sr-only">{caption}</TableCaption>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          {columns.map((column) => (
            <TableHead key={column.key} className={cn(HEAD, column.className)}>
              {column.header}
            </TableHead>
          ))}
          {clickable && (
            <TableHead className={cn(HEAD, "hidden sm:table-cell")}>
              <span className="sr-only">Open</span>
            </TableHead>
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow
            key={rowKey(row)}
            className={cn("group", clickable && "cursor-pointer")}
            onClick={clickable ? (event) => openRow(event, row) : undefined}
          >
            {columns.map((column, index) => (
              <TableCell
                key={column.key}
                data-label={column.header}
                className={cn(
                  "px-3",
                  index === 0 && "max-w-0 min-w-40 py-2.5 sm:max-w-none",
                  column.className,
                )}
              >
                {column.cell(row)}
              </TableCell>
            ))}
            {clickable && (
              <TableCell
                data-stack-skip=""
                className="hidden w-8 px-2 text-muted-foreground sm:table-cell"
              >
                <ChevronRight
                  aria-hidden="true"
                  className="size-4 rtl:rotate-180"
                />
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** "1 campaign", "3 campaigns": the quiet count beside a card title. */
export function RecordCount({ count, noun }: { count: number; noun: string }) {
  return (
    <span className="text-sm text-muted-foreground">
      {count} {noun}
      {count === 1 ? "" : "s"}
    </span>
  );
}
