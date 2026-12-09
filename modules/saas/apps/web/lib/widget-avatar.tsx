"use client";

import { useState } from "react";

import { BotMark } from "@/lib/bot-mark";

export function WidgetAvatar({ url }: { url?: string }) {
  const src = url?.trim();
  const [failedUrl, setFailedUrl] = useState<string>();
  return (
    <span aria-hidden="true" className="widget-brand-mark">
      {src && /^https?:\/\/[^\s]+$/i.test(src) && failedUrl !== src ? (
        // Public bot avatars come from a URL configured by the operator.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          referrerPolicy="no-referrer"
          onError={() => setFailedUrl(src)}
        />
      ) : (
        <BotMark size={21} animated={false} />
      )}
    </span>
  );
}
