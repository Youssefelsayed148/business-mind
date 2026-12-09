"use client";

import { useEffect, useState } from "react";

import { capabilities, type Capabilities } from "./api";
import { useSession } from "./session";

const NONE: Capabilities = {
  client_owned: false,
  manage_bots: false,
  view_tone: false,
  edit_knowledge: false,
  use_playground: false,
  view_readiness: false,
};

/**
 * What this person may do on the bot screens (W2). Platform staff always may. For everyone
 * else the answer comes from `GET /capabilities/{tenant}`, which is all false while
 * client-owned bots are off. Display only: the API checks every action itself.
 */
export function useCapabilities(tenantId: string | undefined): {
  caps: Capabilities;
  loading: boolean;
} {
  const { me } = useSession();
  const staff = !!me?.is_platform_staff;
  const [answer, setAnswer] = useState<{
    tenantId: string;
    caps: Capabilities;
  } | null>(null);
  useEffect(() => {
    if (!tenantId || !me || staff) return;
    let cancelled = false;
    capabilities(tenantId)
      .then((caps) => {
        if (!cancelled) setAnswer({ tenantId, caps });
      })
      .catch(() => {
        if (!cancelled) setAnswer({ tenantId, caps: NONE });
      });
    return () => {
      cancelled = true;
    };
  }, [tenantId, me, staff]);
  if (staff) {
    return {
      caps: {
        client_owned: false,
        manage_bots: true,
        view_tone: true,
        edit_knowledge: true,
        use_playground: true,
        view_readiness: true,
      },
      loading: false,
    };
  }
  if (!tenantId || !me) return { caps: NONE, loading: !!me };
  if (!answer || answer.tenantId !== tenantId) {
    return { caps: NONE, loading: true };
  }
  return { caps: answer.caps, loading: false };
}
