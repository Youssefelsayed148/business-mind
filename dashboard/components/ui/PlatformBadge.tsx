const platforms: Record<string, { label: string; dot: string }> = {
  instagram: { label: "Instagram", dot: "bg-gradient-to-tr from-amber-400 via-pink-500 to-violet-600" },
  whatsapp: { label: "WhatsApp", dot: "bg-[#25D366]" },
  facebook: { label: "Facebook", dot: "bg-[#1877F2]" },
};

function platformLabel(value?: string | null) {
  if (!value) return "Unknown";
  return platforms[value]?.label || value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

export function PlatformBadge({ platform }: { platform?: string | null }) {
  const dot = (platform && platforms[platform]?.dot) || "bg-slate-400";
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap h-[22px] rounded-md border border-line bg-white px-2 text-xs font-medium text-body">
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {platformLabel(platform)}
    </span>
  );
}
