import { undoWindowExpiredError } from "./errors.js";

/**
 * 10-second server-side soft undo window helpers (REQ-006, AC-006.3, AC-006.4).
 */
export const UNDO_WINDOW_MS = 10_000;

export function getUndoElapsedMs(createdAtIso: string, nowMs: number = Date.now()): number {
  const createdAtMs = Date.parse(createdAtIso);
  if (!Number.isFinite(createdAtMs)) {
    return Number.POSITIVE_INFINITY;
  }
  return nowMs - createdAtMs;
}

export function isWithinUndoWindow(
  createdAtIso: string,
  nowMs: number = Date.now(),
  windowMs: number = UNDO_WINDOW_MS,
): boolean {
  const elapsed = getUndoElapsedMs(createdAtIso, nowMs);
  return Number.isFinite(elapsed) && elapsed >= 0 && elapsed <= windowMs;
}

export function getUndoRemainingMs(
  createdAtIso: string,
  nowMs: number = Date.now(),
  windowMs: number = UNDO_WINDOW_MS,
): number {
  const elapsed = getUndoElapsedMs(createdAtIso, nowMs);
  if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed > windowMs) {
    return 0;
  }
  return windowMs - elapsed;
}

export function assertWithinUndoWindow(
  createdAtIso: string,
  nowMs: number = Date.now(),
  windowMs: number = UNDO_WINDOW_MS,
): void {
  if (!isWithinUndoWindow(createdAtIso, nowMs, windowMs)) {
    throw undoWindowExpiredError();
  }
}
