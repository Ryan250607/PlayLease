"use strict";
const DRAFT_PREFIX = "aurel:draft:v1:";
export function draftRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
}
export function readDraft(key) {
  try {
    const value = JSON.parse(
      localStorage.getItem(DRAFT_PREFIX + key) || "null",
    );
    if (
      !value ||
      typeof value !== "object" ||
      Date.now() - value.savedAt > 30 * 86400000
    )
      return null;
    return value;
  } catch {
    return null;
  }
}
export function writeDraft(key, fields, meta = {}) {
  try {
    localStorage.setItem(
      DRAFT_PREFIX + key,
      JSON.stringify({ fields, meta, savedAt: Date.now() }),
    );
    return true;
  } catch {
    return false;
  }
}
export function clearDraft(key) {
  try {
    localStorage.removeItem(DRAFT_PREFIX + key);
  } catch {}
}
export function clearLeaseDrafts(id, requestId = null) {
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(DRAFT_PREFIX)) continue;
      const item = JSON.parse(localStorage.getItem(key) || "null");
      if (
        item?.meta?.leaseId === id ||
        (requestId && item?.fields?.client_request_id === requestId)
      )
        localStorage.removeItem(key);
    }
  } catch {}
}
