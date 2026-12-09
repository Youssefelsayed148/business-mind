export function TableWrap({ children }: { children: React.ReactNode }) {
  return <div className="min-w-0 max-w-full overflow-x-auto rounded-xl border border-line bg-white">{children}</div>;
}

export const tableClass = "w-full border-collapse text-left text-[13.5px] tabular";
export const theadRowClass = "eyebrow border-b border-line bg-surface-2 text-subtle";
export const thClass = "whitespace-nowrap px-4 py-2.5 font-medium";
export const trClass = "border-b border-line align-middle transition-colors duration-100 last:border-0 hover:bg-surface-2";
export const tdClass = "px-4 py-3 text-body";
