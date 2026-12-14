/** Round initial of a person or item. Decorative: the name is always written next to it. */
export function InitialAvatar({ name }: { name: string }) {
  const initial = Array.from(name.trim())[0]?.toUpperCase() ?? "?";
  return (
    <span
      aria-hidden="true"
      className="grid size-9 shrink-0 place-items-center rounded-full bg-[var(--accent-soft)] text-sm font-semibold text-[var(--accent)]"
    >
      {initial}
    </span>
  );
}
