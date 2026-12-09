import type { InputHTMLAttributes, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

type BaseProps = {
  label: string;
  hint?: string;
};

// min-w-0 / w-full: a select is otherwise as wide as its longest option and can push the page sideways.
const labelClass = "grid min-w-0 gap-1.5 text-[13px] font-medium text-ink";
const control =
  "w-full min-w-0 rounded-md border border-line-strong bg-white px-3 text-[13.5px] font-normal text-ink outline-none transition-colors duration-100 placeholder:text-subtle hover:border-subtle/60 focus:border-brand-600 focus:ring-[3px] focus:ring-brand-600/15 disabled:cursor-not-allowed disabled:bg-surface-3 disabled:text-muted";
const hintClass = "text-xs font-normal leading-5 text-muted";

export function Field({ label, hint, ...props }: BaseProps & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className={labelClass}>
      <span>{label}</span>
      <input className={`h-9 ${control}`} {...props} />
      {hint ? <span className={hintClass}>{hint}</span> : null}
    </label>
  );
}

export function TextArea({ label, hint, ...props }: BaseProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <label className={labelClass}>
      <span>{label}</span>
      <textarea className={`min-h-28 py-2 leading-6 ${control}`} {...props} />
      {hint ? <span className={hintClass}>{hint}</span> : null}
    </label>
  );
}

export function Select({ label, hint, children, ...props }: BaseProps & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <label className={labelClass}>
      <span>{label}</span>
      <select className={`h-9 cursor-pointer pr-8 ${control}`} {...props}>
        {children}
      </select>
      {hint ? <span className={hintClass}>{hint}</span> : null}
    </label>
  );
}
