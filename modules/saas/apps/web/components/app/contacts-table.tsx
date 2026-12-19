"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { MouseEvent } from "react";

import { ChannelBadges } from "@/components/app/channel-badges";
import { InitialAvatar } from "@/components/app/initial-avatar";
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { Contact } from "@/lib/api";
import { LabelBadge } from "@/lib/labels";

const HEAD = "px-3 text-xs uppercase tracking-wide text-muted-foreground";

function channelsOf(contact: Contact): string[] {
  if (contact.channels?.length) return contact.channels;
  return contact.source_channel ? [contact.source_channel] : [];
}

/** Contacts as clickable rows. The name stays a real link for keyboard and screen readers. */
export function ContactsTable({
  tenantId,
  contacts,
}: {
  tenantId: string;
  contacts: Contact[];
}) {
  const router = useRouter();

  function openRow(event: MouseEvent, href: string) {
    if ((event.target as HTMLElement).closest("a,button")) return;
    if (window.getSelection()?.toString()) return;
    router.push(href);
  }

  return (
    <Table>
      <TableCaption className="sr-only">Contact list</TableCaption>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className={HEAD}>Name</TableHead>
          <TableHead className={`${HEAD} hidden md:table-cell`}>
            Email
          </TableHead>
          <TableHead className={`${HEAD} hidden xl:table-cell`}>
            Phone
          </TableHead>
          <TableHead className={`${HEAD} hidden sm:table-cell`}>
            Channels
          </TableHead>
          <TableHead className={HEAD}>Stage</TableHead>
          <TableHead className={`${HEAD} hidden lg:table-cell`}>
            Updated
          </TableHead>
          <TableHead className={`${HEAD} hidden sm:table-cell`}>
            <span className="sr-only">Open</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {contacts.map((contact) => {
          const href = `/app/${tenantId}/contacts/${contact.id}`;
          const channels = channelsOf(contact);
          return (
            <TableRow
              key={contact.id}
              className="group cursor-pointer"
              onClick={(event) => openRow(event, href)}
            >
              <TableCell
                data-label="Name"
                className="max-w-0 min-w-40 px-3 py-2.5 sm:max-w-none"
              >
                <span className="flex items-center gap-3">
                  <InitialAvatar name={contact.display_name} />
                  <span className="flex min-w-0 flex-col items-start gap-0.5">
                    <Link
                      href={href}
                      data-slot="contact-link"
                      className="max-w-full truncate font-medium text-foreground no-underline group-hover:text-[var(--accent)]"
                    >
                      <bdi>{contact.display_name || "Unnamed contact"}</bdi>
                    </Link>
                    <span
                      data-stack-dup=""
                      className="max-w-full truncate text-xs text-muted-foreground md:hidden"
                    >
                      <bdi dir="ltr">{contact.email || contact.phone}</bdi>
                    </span>
                    <span data-stack-dup="" className="sm:hidden">
                      <ChannelBadges channels={channels} />
                    </span>
                  </span>
                </span>
              </TableCell>
              <TableCell data-label="Email" className="hidden px-3 md:table-cell">
                <bdi dir="ltr">{contact.email}</bdi>
              </TableCell>
              <TableCell data-label="Phone" className="hidden px-3 xl:table-cell">
                <bdi dir="ltr">{contact.phone}</bdi>
              </TableCell>
              <TableCell data-label="Channels" className="hidden px-3 sm:table-cell">
                <span data-testid="contact-channels">
                  <ChannelBadges channels={channels} />
                </span>
              </TableCell>
              <TableCell data-label="Stage" className="px-3">
                <LabelBadge value={contact.stage} />
              </TableCell>
              <TableCell data-label="Updated" className="hidden px-3 text-muted-foreground lg:table-cell">
                {new Date(contact.updated_at).toLocaleDateString()}
              </TableCell>
              <TableCell
                data-stack-skip=""
                className="hidden w-8 px-2 text-muted-foreground sm:table-cell"
              >
                <ChevronRight
                  aria-hidden="true"
                  className="size-4 rtl:rotate-180"
                />
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
