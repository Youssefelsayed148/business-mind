import { redirect } from "next/navigation";

export default async function FacebookIndex({
  params,
}: {
  params: Promise<{ tenant: string }>;
}) {
  const { tenant } = await params;
  redirect(`/app/${encodeURIComponent(tenant)}/facebook/campaigns`);
}
