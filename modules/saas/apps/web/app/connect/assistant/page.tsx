import { AssistantConsent } from "@/lib/assistant-consent";

const FIELDS = [
  "client_id",
  "redirect_uri",
  "response_type",
  "code_challenge",
  "code_challenge_method",
  "resource",
  "state",
] as const;

/**
 * "Allow this assistant?" The API's /oauth/authorize sends the browser here with the
 * authorization request in the query. Outside the workspace shell: the person picks the
 * organizations on the page itself.
 */
export default async function AssistantConsentPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const query = await searchParams;
  const request: Record<string, string> = {};
  for (const field of FIELDS) {
    const value = query[field];
    if (typeof value === "string") request[field] = value;
  }
  return (
    <main className="workspace-content" id="main">
      <AssistantConsent request={request} />
    </main>
  );
}
