import { AlertCircle, Loader2 } from "lucide-react";

export function DataState({ error, loading }: { error?: string | null; loading?: boolean }) {
  if (loading)
    return (
      <p className="inline-flex items-center gap-2 text-sm font-medium text-muted" role="status">
        <Loader2 className="h-4 w-4 animate-spin text-brand-600" aria-hidden="true" />
        Loading…
      </p>
    );
  if (error)
    return (
      <p className="flex items-start gap-2.5 rounded-lg border border-red-200 bg-red-50 px-3.5 py-3 text-sm font-medium text-red-700" role="alert">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        {error}
      </p>
    );
  return null;
}
