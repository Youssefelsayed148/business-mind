"use client";

import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import * as api from "@/lib/api";
import { Field, Notice } from "@/lib/ui";

/** "Add contact" button and its form. An email or a phone number is required. */
export function AddContactDialog({
  tenantId,
  onCreated,
}: {
  tenantId: string;
  onCreated: () => Promise<void> | void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api.createContact(tenantId, {
        display_name: name,
        email: email || undefined,
        phone: phone || undefined,
      });
      setName("");
      setEmail("");
      setPhone("");
      setOpen(false);
      await onCreated();
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not create contact.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        setError(null);
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <Plus aria-hidden="true" data-icon="inline-start" />
          Add contact
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto p-5 sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add contact</DialogTitle>
          <DialogDescription>
            Add an email or a phone number so you can reach this person.
          </DialogDescription>
        </DialogHeader>
        {error && <Notice tone="error" message={error} scope="item" />}
        <form onSubmit={create}>
          <Field label="Name">
            {(control) => (
              <Input
                {...control}
                className="h-10"
                dir="auto"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={200}
              />
            )}
          </Field>
          <Field label="Email">
            {(control) => (
              <Input
                {...control}
                className="h-10"
                type="email"
                dir="ltr"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            )}
          </Field>
          <Field label="Phone">
            {(control) => (
              <Input
                {...control}
                className="h-10"
                dir="ltr"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                maxLength={64}
              />
            )}
          </Field>
          <Button
            type="submit"
            size="lg"
            className="self-end"
            disabled={saving || (!email && !phone)}
          >
            Create contact
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
