"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AddContactDialog } from "@/components/app/add-contact-dialog";
import { ContactsTable } from "@/components/app/contacts-table";
import { channelOptions } from "@/lib/insights";
import * as api from "@/lib/api";
import type { Contact } from "@/lib/api";
import { roleSatisfies, useSession } from "@/lib/session";
import { useCustomerLinksAvailable } from "@/lib/use-customer-links";
import {
  Card,
  Empty,
  Field,
  LinkButton,
  Loading,
  Notice,
  PageHeader,
} from "@/lib/ui";

import "@/app/contacts-screen.css";

/** Where a contact came from: a channel conversation, the website, or typed in. */
const CONTACT_SOURCES = [
  ["", "All sources"],
  ["channel_lead", "Channel leads"],
  ["website", "Website"],
  ["manual", "Added by hand"],
] as const;

export default function ContactsPage() {
  const { tenant: tenantId } = useParams<{ tenant: string }>();
  const { roleIn } = useSession();
  const canEdit = roleSatisfies(roleIn(tenantId), "editor");
  const canExport = roleSatisfies(roleIn(tenantId), "admin");
  const showPeople = useCustomerLinksAvailable(tenantId, canExport);
  const [contacts, setContacts] = useState<Contact[] | null>(null);
  const [channel, setChannel] = useState("");
  const [source, setSource] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setContacts(
        await api.listContacts(tenantId, {
          channel: channel || undefined,
          source: source || undefined,
        }),
      );
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not load contacts.",
      );
    }
  }, [tenantId, channel, source]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [load]);

  return (
    <main className="contacts-page">
      <PageHeader
        title="Contacts"
        purpose="Keep visitor details, consent and conversation history together."
        actions={
          <>
            {showPeople && (
              <LinkButton
                variant="secondary"
                icon="team"
                href={`/app/${tenantId}/contacts/links`}
              >
                People across channels
              </LinkButton>
            )}
            {canExport && contacts && contacts.length > 0 && (
              <LinkButton
                variant="secondary"
                icon="download"
                className="contacts-export"
                href={api.contactsExportUrl(tenantId, { channel, source })}
              >
                Export CSV
              </LinkButton>
            )}
            {canEdit && (
              <AddContactDialog tenantId={tenantId} onCreated={load} />
            )}
          </>
        }
      />
      {error && <Notice tone="error" message={error} />}
      {contacts === null ? (
        <Loading />
      ) : contacts.length === 0 && !channel && !source ? (
        <Empty>
          Contacts captured through the widget lead form will appear here.
        </Empty>
      ) : (
        <Card
          title="All contacts"
          actions={
            <div className="contacts-card-tools">
              <span className="contacts-count">{contacts.length} contacts</span>
              <Field label="Channel">
                {(control) => (
                  <select
                    {...control}
                    data-testid="contacts-channel-filter"
                    value={channel}
                    onChange={(event) => setChannel(event.target.value)}
                  >
                    {channelOptions().map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.value === "" ? "All channels" : option.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label="Source">
                {(control) => (
                  <select
                    {...control}
                    data-testid="contacts-source-filter"
                    value={source}
                    onChange={(event) => setSource(event.target.value)}
                  >
                    {CONTACT_SOURCES.map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            </div>
          }
        >
          {contacts.length === 0 ? (
            <p className="muted">No contacts match these filters.</p>
          ) : (
            <ContactsTable tenantId={tenantId} contacts={contacts} />
          )}
        </Card>
      )}
    </main>
  );
}
