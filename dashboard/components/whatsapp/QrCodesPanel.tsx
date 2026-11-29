"use client";

import { useCallback, useEffect, useState } from "react";
import { Copy, Download, QrCode, Trash2 } from "lucide-react";
import { useToast } from "@/components/ToastProvider";
import { Button } from "@/components/ui/Button";
import { Panel } from "@/components/ui/Panel";
import { api } from "@/lib/api";

type QrCodeRow = {
  id: string;
  code: string;
  label: string;
  tag: string | null;
  prefilled_message: string;
  deep_link_url: string;
  created_at: string;
};

export function QrCodesPanel({
  accountId,
  hasOptInKeywords,
}: {
  accountId: string;
  hasOptInKeywords: boolean;
}) {
  const [rows, setRows] = useState<QrCodeRow[]>([]);
  const [label, setLabel] = useState("");
  const [tag, setTag] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const load = useCallback(async () => {
    try {
      setRows(await api.get<QrCodeRow[]>(`/whatsapp/accounts/${accountId}/qr-codes`));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not load QR codes");
    }
    // toast identity is not stable enough to be a dependency here
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function create() {
    setBusy(true);
    try {
      await api.post(`/whatsapp/accounts/${accountId}/qr-codes`, {
        label: label.trim(),
        tag: tag.trim() || null,
      });
      setLabel("");
      setTag("");
      toast.success("QR code created.");
      await load();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not create QR code");
    } finally {
      setBusy(false);
    }
  }

  async function download(row: QrCodeRow, format: "SVG" | "PNG") {
    try {
      const image = await api.get<{ qr_image_url: string }>(
        `/whatsapp/accounts/${accountId}/qr-codes/${row.id}/image?format=${format}`,
      );
      window.open(image.qr_image_url, "_blank", "noopener,noreferrer");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not get the QR image");
    }
  }

  async function remove(row: QrCodeRow) {
    if (
      !window.confirm(
        `Delete "${row.label}"? Printed copies stop working immediately and this cannot be undone.`,
      )
    )
      return;
    try {
      await api.delete(`/whatsapp/accounts/${accountId}/qr-codes/${row.id}`);
      toast.success("QR code deleted.");
      await load();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete QR code");
    }
  }

  return (
    <Panel>
      <h2 className="text-lg font-bold">QR codes</h2>
      <p className="mt-1 text-sm text-muted">
        A customer who scans a code and sends the prefilled message opts in
        and opens a 24-hour reply window. Meta provides no scan statistics, so
        give each printed code its own tag to see which one a customer used in
        their consent history.
      </p>
      {!hasOptInKeywords ? (
        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
          Set at least one opt-in keyword above and save before creating a QR
          code. The code sends that keyword.
        </p>
      ) : (
        <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
          <input
            className="rounded-lg border border-line px-3 py-2 text-sm"
            placeholder="Label, e.g. Table 5 poster"
            maxLength={100}
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
          <input
            className="rounded-lg border border-line px-3 py-2 text-sm"
            placeholder="Tag (optional), e.g. T5"
            maxLength={40}
            pattern="[A-Za-z0-9_-]*"
            value={tag}
            onChange={(event) => setTag(event.target.value)}
          />
          <Button className="gap-2" onClick={create} disabled={busy || !label.trim()}>
            <QrCode className="h-4 w-4" /> Create
          </Button>
        </div>
      )}
      <ul className="mt-4 space-y-3">
        {rows.length === 0 ? (
          <li className="text-sm text-muted">No QR codes yet.</li>
        ) : null}
        {rows.map((row) => (
          <li key={row.id} className="rounded-lg bg-slate-50 p-4">
            <p className="font-semibold">{row.label}</p>
            <p className="mt-1 text-xs text-muted">
              Sends: <span className="font-mono">{row.prefilled_message}</span>
            </p>
            <p className="mt-1 break-all font-mono text-xs">{row.deep_link_url}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button variant="secondary" className="gap-2" onClick={() => download(row, "SVG")}>
                <Download className="h-4 w-4" /> SVG (print)
              </Button>
              <Button variant="secondary" className="gap-2" onClick={() => download(row, "PNG")}>
                <Download className="h-4 w-4" /> PNG
              </Button>
              <Button
                variant="secondary"
                className="gap-2"
                onClick={() =>
                  navigator.clipboard
                    .writeText(row.deep_link_url)
                    .then(() => toast.success("Link copied."))
                }
              >
                <Copy className="h-4 w-4" /> Copy link
              </Button>
              <Button variant="secondary" className="gap-2" onClick={() => remove(row)}>
                <Trash2 className="h-4 w-4" /> Delete
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
