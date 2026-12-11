/**
 * Contact details shown on the public privacy and data-deletion pages.
 *
 * Owner-confirmed on 11 December 2026. Plain text on purpose (one file, no build-time
 * environment), so a change is a one-line commit and a rebuild. Nothing here is a secret.
 */
export const LEGAL_ENTITY = "Osiris Labs Marketing Agency";
export const LEGAL_ADDRESS =
  "7830 Street 83, Area S, Mokattam, Cairo 11571, Egypt";
export const PRIVACY_EMAIL = "info@theosirislabs.com";
/** Days within which a deletion request is completed. Keep equal to the operator runbook (30). */
export const DELETION_DEADLINE_DAYS = 30;
/** Public base of the API, where Meta's deletion status page lives. */
export const API_PUBLIC_BASE = "https://api.business-mind.theosirislabs.com";
