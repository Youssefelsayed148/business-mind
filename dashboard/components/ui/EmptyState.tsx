import { Inbox } from "lucide-react";

export function EmptyState({ title, message }: { title: string; message?: string }) {
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-line-strong bg-white px-6 py-12 text-center">
      <span className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-lg border border-line text-muted">
        <Inbox className="h-[18px] w-[18px]" aria-hidden="true" />
      </span>
      <p className="text-sm font-medium text-ink">{title}</p>
      {message ? <p className="mt-1 max-w-sm text-[13px] leading-6 text-muted">{message}</p> : null}
    </div>
  );
}
