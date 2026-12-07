"use client";

import { type FocusEvent, useCallback, useEffect, useRef } from "react";

import { AlertCircleIcon, CloseIcon } from "@/components/Icons";
import type { FloatingNotification } from "@/lib/notifications";

type Props = {
  notifications: FloatingNotification[];
  onDismiss: (id: string) => void;
};

/** The stack of error notifications at the top right, newest first. */
export function FloatingNotifications({ notifications, onDismiss }: Props) {
  if (notifications.length === 0) return null;
  return (
    <div className="floating-notifications" aria-label="Notifications" aria-live="polite">
      {notifications.map((n) => (
        <NotificationCard key={n.id} notification={n} onDismiss={onDismiss} />
      ))}
    </div>
  );
}

/**
 * One notification. With a duration it dismisses itself, and the remaining time pauses while the pointer is over it
 * or focus is inside it; without one it stays until dismissed or cleared.
 */
function NotificationCard({
  notification,
  onDismiss,
}: {
  notification: FloatingNotification;
  onDismiss: (id: string) => void;
}) {
  const { id, title, message, durationMs } = notification;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const remaining = useRef(durationMs);
  const startedAt = useRef(0);
  const hovered = useRef(false);
  const focused = useRef(false);
  // The latest callback, so a parent re-render does not restart the countdown.
  const dismiss = useRef(onDismiss);
  dismiss.current = onDismiss;

  const stop = useCallback(() => {
    if (timer.current === null) return;
    clearTimeout(timer.current);
    timer.current = null;
    remaining.current = Math.max(0, remaining.current - (Date.now() - startedAt.current));
  }, []);

  const start = useCallback(() => {
    if (durationMs <= 0 || timer.current !== null || hovered.current || focused.current) return;
    startedAt.current = Date.now();
    timer.current = setTimeout(() => {
      timer.current = null;
      dismiss.current(id);
    }, remaining.current);
  }, [durationMs, id]);

  useEffect(() => {
    remaining.current = durationMs;
    start();
    return () => {
      if (timer.current !== null) clearTimeout(timer.current);
      timer.current = null;
    };
  }, [durationMs, start]);

  const onBlur = (e: FocusEvent<HTMLDivElement>) => {
    if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
    focused.current = false;
    start();
  };

  return (
    <div
      className={`floating-notification floating-notification-${notification.variant}`}
      role="alert"
      onMouseEnter={() => {
        hovered.current = true;
        stop();
      }}
      onMouseLeave={() => {
        hovered.current = false;
        start();
      }}
      onFocus={() => {
        focused.current = true;
        stop();
      }}
      onBlur={onBlur}
    >
      <span className="floating-notification-icon">
        <AlertCircleIcon size={18} />
      </span>
      <div className="floating-notification-body">
        <div className="floating-notification-title">{title}</div>
        {message ? <div className="floating-notification-message">{message}</div> : null}
      </div>
      <button
        type="button"
        className="floating-notification-close"
        aria-label={`Dismiss: ${title}`}
        onClick={() => onDismiss(id)}
      >
        <CloseIcon size={14} />
      </button>
    </div>
  );
}
