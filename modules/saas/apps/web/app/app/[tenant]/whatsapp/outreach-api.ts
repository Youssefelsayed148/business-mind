/**
 * Where the contacts, templates and QR code pages get their data (Phase D, D2b): Business
 * Mind's native routes (`lib/meta/whatsapp-outreach`) when `meta_native` is on, otherwise
 * Many through the SaaS proxy, exactly as before. Both answer in the same page shapes.
 */
import {
  changeWhatsappConsent,
  createWhatsappQrCode,
  createWhatsappTemplate,
  deleteWhatsappQrCode,
  deleteWhatsappTemplate,
  getWhatsappContact,
  importWhatsappContacts,
  listWhatsappContacts,
  listWhatsappQrCodes,
  listWhatsappTemplates,
  submitWhatsappTemplate,
  syncWhatsappTemplates,
  testSendWhatsappTemplate,
  updateWhatsappTemplate,
  whatsappQrImage,
  type WhatsappImportResult,
  type WhatsappTemplateInput,
} from "@/lib/meta/whatsapp-outreach";
import { manyRequest } from "@/lib/many";
import type {
  WhatsappContact,
  WhatsappContactDetail,
  WhatsappQrCode,
  WhatsappTemplate,
} from "@/lib/whatsapp-types";

export interface OutreachApi {
  listContacts(filter: {
    accountId: string;
    consent?: string;
    search?: string;
  }): Promise<{ items: WhatsappContact[] }>;
  getContact(contactId: string): Promise<WhatsappContactDetail>;
  changeConsent(
    contactId: string,
    action: "grant" | "revoke",
    proof: string,
  ): Promise<unknown>;
  importContacts(
    accountId: string,
    attestation: string,
    file: File,
  ): Promise<WhatsappImportResult>;
  listTemplates(accountId: string): Promise<WhatsappTemplate[]>;
  createTemplate(
    accountId: string,
    input: WhatsappTemplateInput,
  ): Promise<unknown>;
  updateTemplate(
    templateId: string,
    input: WhatsappTemplateInput,
  ): Promise<unknown>;
  submitTemplate(templateId: string): Promise<unknown>;
  deleteTemplate(templateId: string): Promise<unknown>;
  syncTemplates(accountId: string): Promise<unknown>;
  testSend(
    templateId: string,
    contactId: string,
    variables: Record<string, string>,
  ): Promise<{ accepted: boolean }>;
  listQrCodes(accountId: string): Promise<WhatsappQrCode[]>;
  createQrCode(
    accountId: string,
    input: { label: string; tag: string | null },
  ): Promise<unknown>;
  qrImage(
    accountId: string,
    qrId: string,
    format: "SVG" | "PNG",
  ): Promise<{ qr_image_url?: unknown }>;
  deleteQrCode(accountId: string, qrId: string): Promise<unknown>;
}

export function nativeOutreachApi(tenantId: string): OutreachApi {
  return {
    listContacts: (filter) => listWhatsappContacts(tenantId, filter),
    getContact: (contactId) => getWhatsappContact(tenantId, contactId),
    changeConsent: (contactId, action, proof) =>
      changeWhatsappConsent(tenantId, contactId, action, proof),
    importContacts: (accountId, attestation, file) =>
      importWhatsappContacts(tenantId, accountId, attestation, file),
    listTemplates: (accountId) => listWhatsappTemplates(tenantId, accountId),
    createTemplate: (accountId, input) =>
      createWhatsappTemplate(tenantId, accountId, input),
    updateTemplate: (templateId, input) =>
      updateWhatsappTemplate(tenantId, templateId, input),
    submitTemplate: (templateId) =>
      submitWhatsappTemplate(tenantId, templateId),
    deleteTemplate: (templateId) =>
      deleteWhatsappTemplate(tenantId, templateId),
    syncTemplates: (accountId) => syncWhatsappTemplates(tenantId, accountId),
    testSend: (templateId, contactId, variables) =>
      testSendWhatsappTemplate(tenantId, templateId, contactId, variables),
    listQrCodes: (accountId) => listWhatsappQrCodes(tenantId, accountId),
    createQrCode: (accountId, input) =>
      createWhatsappQrCode(tenantId, accountId, input),
    qrImage: (accountId, qrId, format) =>
      whatsappQrImage(tenantId, accountId, qrId, format),
    deleteQrCode: (accountId, qrId) =>
      deleteWhatsappQrCode(tenantId, accountId, qrId),
  };
}

/** The Many paths the pages used before D2b (unchanged behaviour while the flag is off). */
export function manyOutreachApi(tenantId: string): OutreachApi {
  const scope = { kind: "org", tenantId } as const;
  const qr = (accountId: string, rest = "") =>
    `whatsapp/accounts/${accountId}/qr-codes${rest}`;
  return {
    listContacts: ({ accountId, consent, search }) => {
      const params = new URLSearchParams({ account_id: accountId });
      if (search) params.set("search", search);
      if (consent) params.set("consent", consent);
      return manyRequest(scope, "GET", `whatsapp/contacts?${params}`);
    },
    getContact: (contactId) =>
      manyRequest(scope, "GET", `whatsapp/contacts/${contactId}`),
    changeConsent: (contactId, action, proof) =>
      manyRequest(scope, "POST", `whatsapp/contacts/${contactId}/${action}`, {
        proof,
      }),
    importContacts: (accountId, attestation, file) => {
      const body = new FormData();
      body.set("account_id", accountId);
      body.set("attestation", attestation);
      body.set("file", file);
      return manyRequest(scope, "POST", "whatsapp/contacts/import", body);
    },
    listTemplates: (accountId) =>
      manyRequest(scope, "GET", `whatsapp/templates?account_id=${accountId}`),
    createTemplate: (accountId, input) =>
      manyRequest(scope, "POST", "whatsapp/templates", {
        account_id: accountId,
        ...input,
      }),
    updateTemplate: (templateId, input) =>
      manyRequest(scope, "PATCH", `whatsapp/templates/${templateId}`, input),
    submitTemplate: (templateId) =>
      manyRequest(scope, "POST", `whatsapp/templates/${templateId}/submit`),
    deleteTemplate: (templateId) =>
      manyRequest(scope, "DELETE", `whatsapp/templates/${templateId}`),
    syncTemplates: (accountId) =>
      manyRequest(
        scope,
        "POST",
        `whatsapp/accounts/${accountId}/templates/sync`,
      ),
    testSend: (templateId, contactId, variables) =>
      manyRequest(scope, "POST", `whatsapp/templates/${templateId}/test-send`, {
        contact_id: contactId,
        variables,
      }),
    listQrCodes: (accountId) => manyRequest(scope, "GET", qr(accountId)),
    createQrCode: (accountId, input) =>
      manyRequest(scope, "POST", qr(accountId), input),
    qrImage: (accountId, qrId, format) =>
      manyRequest(
        scope,
        "GET",
        qr(accountId, `/${encodeURIComponent(qrId)}/image?format=${format}`),
      ),
    deleteQrCode: (accountId, qrId) =>
      manyRequest(
        scope,
        "DELETE",
        qr(accountId, `/${encodeURIComponent(qrId)}`),
      ),
  };
}
