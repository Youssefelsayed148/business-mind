/**
 * Contact details shown on the public privacy and data-deletion pages.
 *
 * OWNER INPUT: replace the bracketed values before the first public deploy. They are plain text
 * on purpose (one file, no build-time environment), so the change is a one-line commit and a
 * rebuild. Nothing here is a secret.
 */
export const LEGAL_ENTITY = "[COMPANY LEGAL NAME]";
export const LEGAL_ADDRESS = "[REGISTERED ADDRESS]";
export const PRIVACY_EMAIL = "[PRIVACY EMAIL]";
/** Days within which a deletion request is completed. Keep equal to the operator runbook (30). */
export const DELETION_DEADLINE_DAYS = 30;
/** Public base of the Many service, where Meta's deletion status page lives. */
export const MANY_PUBLIC_BASE = "https://many.business-mind.theosirislabs.com";
