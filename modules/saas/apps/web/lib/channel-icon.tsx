import type { SVGProps } from "react";

export interface ChannelIconProps extends SVGProps<SVGSVGElement> {
  channel?: string | null;
  size?: number;
}

/**
 * Universal SVG channel icon for WhatsApp, Messenger, Instagram, and Website.
 * Stylable via CSS and data-channel attribute.
 */
export function ChannelIcon({
  channel,
  size = 14,
  className = "",
  ...props
}: ChannelIconProps) {
  const norm = (channel ?? "website").toLowerCase().trim();

  if (norm === "whatsapp") {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="currentColor"
        className={`channel-icon is-whatsapp ${className}`}
        aria-hidden="true"
        {...props}
      >
        <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" />
      </svg>
    );
  }

  if (norm === "messenger") {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="currentColor"
        className={`channel-icon is-messenger ${className}`}
        aria-hidden="true"
        {...props}
      >
        <path d="M12 2C6.477 2 2 6.145 2 11.258c0 2.914 1.453 5.516 3.734 7.215V22l3.383-1.859c.918.254 1.887.391 2.883.391 5.523 0 10-4.145 10-9.258C22 6.145 17.523 2 12 2zm1.066 12.449l-2.559-2.73-4.996 2.73 5.492-5.832 2.625 2.73 4.93-2.73-5.492 5.832z" />
      </svg>
    );
  }

  if (norm === "instagram") {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={`channel-icon is-instagram ${className}`}
        aria-hidden="true"
        {...props}
      >
        <rect x="2" y="2" width="20" height="20" rx="5" ry="5" />
        <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z" />
        <line x1="17.5" y1="6.5" x2="17.51" y2="6.5" />
      </svg>
    );
  }

  // Default: Website / Web Widget (Globe icon)
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`channel-icon is-website ${className}`}
      aria-hidden="true"
      {...props}
    >
      <circle cx="12" cy="12" r="10" />
      <line x1="2" y1="12" x2="22" y2="12" />
      <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10z" />
    </svg>
  );
}

/**
 * Compact pill displaying channel icon + humanized label
 */
export function ChannelPill({
  channel,
  className = "",
}: {
  channel?: string | null;
  className?: string;
}) {
  const norm = (channel ?? "website").toLowerCase().trim();
  const label =
    norm === "whatsapp"
      ? "WhatsApp"
      : norm === "messenger"
        ? "Messenger"
        : norm === "instagram"
          ? "Instagram"
          : "Website";

  return (
    <span
      className={`channel-pill channel-pill-${norm} ${className}`}
      data-channel={norm}
      title={label}
    >
      <ChannelIcon channel={norm} size={11} />
      <span>{label}</span>
    </span>
  );
}

