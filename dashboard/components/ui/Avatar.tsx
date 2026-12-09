function initialsFor(value?: string | null) {
  if (!value) return "?";
  const words = value.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0]}${words[1][0]}`.toUpperCase();
}

const tones = [
  "bg-brand-50 text-brand-700",
  "bg-sky-50 text-sky-700",
  "bg-violet-50 text-violet-700",
  "bg-amber-50 text-amber-800",
  "bg-surface-3 text-body",
];

function toneFor(value?: string | null) {
  const source = value || "";
  const index = Array.from(source).reduce((sum, char) => sum + char.charCodeAt(0), 0) % tones.length;
  return tones[index];
}

export function Avatar({ label, size = "md" }: { label?: string | null; size?: "sm" | "md" | "lg" }) {
  const sizes = {
    sm: "h-7 w-7 text-[10px]",
    md: "h-9 w-9 text-xs",
    lg: "h-10 w-10 text-sm",
  };
  return (
    <span className={`inline-flex shrink-0 items-center justify-center rounded-full font-mono font-medium ${sizes[size]} ${toneFor(label)}`}>
      {initialsFor(label)}
    </span>
  );
}
