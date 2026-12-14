import { Lightbulb } from "lucide-react";

/** Plain sentences worked out from the numbers on the page. Renders nothing when empty. */
export function InsightList({ lines }: { lines: ReadonlyArray<string> }) {
  if (!lines.length) return null;
  return (
    <ul
      data-slot="insight-list"
      data-testid="insight-lines"
      className="m-0 grid list-none gap-2 p-0"
    >
      {lines.map((line) => (
        <li
          key={line}
          data-slot="insight-line"
          className="flex items-start gap-2 text-sm"
        >
          <Lightbulb
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-[var(--accent)]"
          />
          <span>{line}</span>
        </li>
      ))}
    </ul>
  );
}
