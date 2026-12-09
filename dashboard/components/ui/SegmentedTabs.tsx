/*
 * Segmented filter tabs. Same 32px height as the default Button (size="sm"), so a tab group and
 * the buttons beside it always line up. Control heights in the system:
 *   32px  toolbar controls: Button sm (default), SegmentedTabs
 *   36px  form inputs / selects, Button md
 *   40px  primary form submit, Button lg
 */
export type SegmentedTab<T extends string> = { value: T; label: string; count?: number };

export function SegmentedTabs<T extends string>({
  tabs,
  value,
  onChange,
  className = "",
  ariaLabel,
}: {
  tabs: Array<SegmentedTab<T>>;
  value: T;
  onChange: (value: T) => void;
  className?: string;
  ariaLabel?: string;
}) {
  return (
    <div role="tablist" aria-label={ariaLabel} className={`inline-flex h-8 min-w-0 max-w-full items-center gap-0.5 overflow-x-auto rounded-md border border-line bg-frame p-0.5 ${className}`}>
      {tabs.map((tab) => {
        const active = tab.value === value;
        return (
          <button
            key={tab.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(tab.value)}
            className={`inline-flex h-full shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[4px] px-2.5 text-[13px] font-medium transition-colors duration-100 ${
              active ? "bg-white text-ink ring-1 ring-line" : "text-muted hover:text-ink"
            }`}
          >
            {tab.label}
            {tab.count && tab.count > 0 ? (
              <span className={`tabular rounded px-1 text-[11px] leading-4 ${active ? "bg-surface-3 text-body" : "bg-ink/[0.05] text-muted"}`}>{tab.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
