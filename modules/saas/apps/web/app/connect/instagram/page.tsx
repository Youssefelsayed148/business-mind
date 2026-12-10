import { InstagramConnectCallback } from "@/lib/meta/components";

function one(value: string | string[] | undefined): string | null {
  return typeof value === "string" && value ? value.slice(0, 2048) : null;
}

/**
 * Instagram connect callback (D5c). Meta sends the browser here (the server's
 * INSTAGRAM_OAUTH_REDIRECT_URI) with `code` and `state`, or with `error` when the person
 * cancelled. The page posts them once to the organization's callback route and shows the
 * result. Outside the workspace shell: the organization comes from this tab's own record.
 */
export default async function InstagramConnectCallbackPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const query = await searchParams;
  return (
    <main className="workspace-content" id="main">
      <InstagramConnectCallback
        code={one(query.code)}
        state={one(query.state)}
        error={one(query.error)}
      />
    </main>
  );
}
