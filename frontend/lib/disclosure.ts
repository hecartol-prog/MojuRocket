export type DisclosureStatus = {
  is_unlocked?: boolean | null;
};

/**
 * Identity disclosure is decided only by the project disclosure response.
 * Client subscription state must never be used as an authorization signal.
 */
export function isDisclosureUnlocked(status: DisclosureStatus | null | undefined): boolean {
  return status?.is_unlocked === true;
}
