"use client";

import Link from "next/link";
import { useState } from "react";

import {
  RecordCount,
  RecordName,
  RecordTable,
} from "@/components/app/record-table";
import { PageState } from "@/lib/page-state";
import { safeHttpUrl } from "@/lib/safe-url";
import { useManyData } from "@/lib/use-many";
import {
  Button,
  Card,
  ConfirmAction,
  Empty,
  Field,
  Notice,
  PageHeader,
} from "@/lib/ui";
import { type WhatsappQrCode } from "@/lib/whatsapp-types";

import { actionMessage, useWhatsapp } from "../whatsapp-shell";

import "@/app/whatsapp-screen.css";

/**
 * Message QR codes of the selected WhatsApp number. A customer who scans a code and sends its
 * prefilled message (the opt-in keyword) opts in and opens a 24-hour reply window. Meta gives no
 * scan statistics, so each printed code can carry its own tag. The image is a Meta-hosted link
 * that opens in a new tab; the page never relays image bytes.
 */
export default function WhatsappQrCodesPage() {
  const {
    tenantId,
    account,
    health,
    outreachDisabled,
    notify,
    native,
    outreach,
  } = useWhatsapp();
  const base = `/app/${tenantId}/whatsapp`;
  // Native numbers carry their keywords (set on Channels); Many sends them with the health.
  const keywords = native ? account.opt_in_keywords : health?.opt_in_keywords;
  const hasOptInKeywords = (keywords ?? []).length > 0;
  const keywordsHref = native ? `/app/${tenantId}/channels` : `${base}/health`;
  const [label, setLabel] = useState("");
  const [tag, setTag] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data, status, reload } = useManyData<WhatsappQrCode[]>(
    () => outreach.listQrCodes(account.id),
    `${native ? "native" : "many"}:${account.id}`,
    {
      isEmpty: (rows) => rows.length === 0,
      emptyMessage: "No QR codes yet.",
    },
  );

  const tagValid = /^[A-Za-z0-9_-]*$/.test(tag);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      await outreach.createQrCode(account.id, {
        label: label.trim(),
        tag: tag.trim() || null,
      });
      setLabel("");
      setTag("");
      notify("QR code created.");
      reload();
    } catch (caught) {
      setError(actionMessage(caught, "Could not create the QR code."));
    } finally {
      setBusy(false);
    }
  }

  async function openImage(row: WhatsappQrCode, format: "SVG" | "PNG") {
    setError(null);
    try {
      const image = await outreach.qrImage(account.id, row.id, format);
      const url = safeHttpUrl(image.qr_image_url);
      if (!url) throw new Error("The service returned no usable image link.");
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (caught) {
      setError(actionMessage(caught, "Could not get the QR image."));
    }
  }

  async function copyLink(row: WhatsappQrCode) {
    try {
      await navigator.clipboard.writeText(row.deep_link_url);
      notify("Link copied.");
    } catch {
      setError("Could not copy the link. Select it and copy it by hand.");
    }
  }

  async function remove(row: WhatsappQrCode) {
    setError(null);
    try {
      await outreach.deleteQrCode(account.id, row.id);
      notify("QR code deleted.");
      reload();
    } catch (caught) {
      setError(actionMessage(caught, "Could not delete the QR code."));
    }
  }

  return (
    <>
      <PageHeader
        title="WhatsApp QR codes"
        purpose="A customer who scans a code and sends its message opts in and opens a 24-hour reply window. Give each printed code its own tag to tell them apart in the consent history."
      />
      {error && (
        <div data-testid="wa-qr-error">
          <Notice message={error} tone="error" scope="item" />
        </div>
      )}
      <Card title="New QR code" data-testid="wa-qr-create">
        {!hasOptInKeywords ? (
          <div data-testid="wa-qr-no-keywords">
            <Notice
              message="Set at least one opt-in keyword and save it before creating a QR code. The code sends that keyword."
              tone="info"
              scope="item"
            />
            <p>
              <Link href={keywordsHref}>
                {native ? "Open Channels" : "Open the Health tab"}
              </Link>
            </p>
          </div>
        ) : (
          <div className="wa-form">
            <div className="wa-two">
              <Field label="Label" hint="For example: Table 5 poster.">
                {(control) => (
                  <input
                    {...control}
                    dir="auto"
                    maxLength={100}
                    data-testid="wa-qr-label"
                    value={label}
                    onChange={(event) => setLabel(event.target.value)}
                  />
                )}
              </Field>
              <Field
                label="Tag (optional)"
                hint="Letters, numbers, dash and underscore only. For example: T5."
                error={
                  tagValid ? undefined : "Use letters, numbers, - and _ only."
                }
              >
                {(control) => (
                  <input
                    {...control}
                    dir="ltr"
                    maxLength={40}
                    data-testid="wa-qr-tag"
                    value={tag}
                    onChange={(event) => setTag(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <div className="action-row">
              <Button
                data-testid="wa-qr-submit"
                onClick={create}
                disabled={
                  busy || outreachDisabled || !label.trim() || !tagValid
                }
              >
                {busy ? "Creating…" : "Create QR code"}
              </Button>
            </div>
          </div>
        )}
      </Card>
      <PageState status={status} homeHref={`/app/${tenantId}`}>
        {data && (
          <div data-testid="wa-qr-list">
            <Card
              title="Your QR codes"
              actions={<RecordCount count={data.length} noun="QR code" />}
            >
              {data.length === 0 ? (
                <Empty>No QR codes yet.</Empty>
              ) : (
                <RecordTable
                  caption="WhatsApp QR codes"
                  rows={data}
                  rowKey={(row) => row.id}
                  columns={[
                    {
                      key: "label",
                      header: "Label",
                      cell: (row) => (
                        <RecordName
                          name={row.label}
                          title={
                            <span
                              dir="auto"
                              className="max-w-full truncate font-medium text-foreground"
                            >
                              {row.label}
                              {row.tag ? ` · ${row.tag}` : ""}
                            </span>
                          }
                          details={
                            <span
                              dir="auto"
                              className="max-w-full truncate text-xs text-muted-foreground md:hidden"
                            >
                              {row.prefilled_message}
                            </span>
                          }
                        />
                      ),
                    },
                    {
                      key: "message",
                      header: "Sends",
                      className: "hidden md:table-cell",
                      cell: (row) => (
                        <span dir="auto">{row.prefilled_message}</span>
                      ),
                    },
                    {
                      key: "link",
                      header: "Link",
                      className: "hidden whitespace-normal lg:table-cell",
                      cell: (row) => (
                        <span dir="ltr" className="wa-qr-link">
                          {row.deep_link_url}
                        </span>
                      ),
                    },
                    {
                      key: "created",
                      header: "Created",
                      className: "hidden text-muted-foreground xl:table-cell",
                      cell: (row) =>
                        new Date(row.created_at).toLocaleDateString(),
                    },
                    {
                      key: "actions",
                      header: "Actions",
                      className: "whitespace-normal",
                      cell: (row) => (
                        <span className="wa-qr-actions">
                          <Button
                            variant="quiet"
                            data-testid={`wa-qr-svg-${row.id}`}
                            onClick={() => void openImage(row, "SVG")}
                          >
                            SVG (print)
                          </Button>
                          <Button
                            variant="quiet"
                            data-testid={`wa-qr-png-${row.id}`}
                            onClick={() => void openImage(row, "PNG")}
                          >
                            PNG
                          </Button>
                          <Button
                            variant="quiet"
                            data-testid={`wa-qr-copy-${row.id}`}
                            onClick={() => void copyLink(row)}
                          >
                            Copy link
                          </Button>
                          <ConfirmAction
                            testId={`wa-qr-delete-${row.id}`}
                            title={`Delete ${row.label}?`}
                            description="Printed copies stop working immediately. This cannot be undone."
                            confirmLabel="Delete QR code"
                            onConfirm={() => void remove(row)}
                          >
                            Delete
                          </ConfirmAction>
                        </span>
                      ),
                    },
                  ]}
                />
              )}
            </Card>
          </div>
        )}
      </PageState>
    </>
  );
}
