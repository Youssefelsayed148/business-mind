/**
 * Where the contacts, templates and QR code pages get their data (Phase D, D2b): Business
 * Mind's native routes (`lib/meta/whatsapp-outreach`). D8: the Many proxy variant is gone.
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
