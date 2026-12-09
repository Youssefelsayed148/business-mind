import { redirect } from "next/navigation";

export default async function InstagramIndex({
  params,
}: {
  params: Promise<{ tenant: string }>;
}) {
  const { tenant } = await params;
  redirect(`/app/${encodeURIComponent(tenant)}/instagram/accounts`);
}
