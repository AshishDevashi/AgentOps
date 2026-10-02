import type { ReactNode } from "react";
import { useEffect, useRef } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CircleAlert,
  FileSearch,
  LoaderCircle,
} from "lucide-react";
import { ApiError } from "./api";

export function Busy() {
  return (
    <div className="notice" role="status">
      <LoaderCircle className="spin" size={18} />
      Loading…
    </div>
  );
}

export function Failure({ error }: { error: unknown }) {
  const message =
    error instanceof Error ? error.message : "A request failed. Please retry.";
  const heading =
    error instanceof ApiError && [403, 404].includes(error.status)
      ? "Access unavailable"
      : "Something went wrong";
  return (
    <div className="notice notice-error" role="alert">
      <CircleAlert size={20} />
      <div>
        <strong>{heading}</strong>
        <p>{message}</p>
      </div>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="notice">
      <FileSearch size={21} />
      <div>{children}</div>
    </div>
  );
}

export function Heading({
  title,
  text,
  action,
}: {
  title: string;
  text?: string;
  action?: ReactNode;
}) {
  return (
    <header className="page-heading">
      <div>
        <h1>{title}</h1>
        {text && <p>{text}</p>}
      </div>
      {action}
    </header>
  );
}

const stateTone: Record<string, string> = {
  LOW: "green",
  MEDIUM: "amber",
  HIGH: "red",
  ENABLED: "green",
  DISABLED: "neutral",
  SUCCEEDED: "green",
  FAILED: "red",
  RUNNING: "blue",
  WAITING_APPROVAL: "amber",
  NEEDS_RECONCILIATION: "red",
  DENIED: "red",
  REJECTED: "red",
  CANCELLED: "neutral",
  PENDING: "amber",
  APPROVED: "green",
  CONSUMED: "green",
};

export function Badge({ state }: { state: string }) {
  const name = state.toUpperCase();
  const label = name.toLowerCase().replaceAll("_", " ");
  return (
    <span className={`badge tone-${stateTone[name] ?? "neutral"}`}>
      {label}
    </span>
  );
}

export function Pages({
  first,
  next,
  back,
}: {
  first: boolean;
  next?: () => void;
  back: () => void;
}) {
  if (first && !next) return null;
  return (
    <nav className="pagination" aria-label="Pagination">
      <button className="button button-subtle" disabled={first} onClick={back}>
        <ArrowLeft size={16} />
        Previous
      </button>
      <button className="button button-subtle" disabled={!next} onClick={next}>
        Next
        <ArrowRight size={16} />
      </button>
    </nav>
  );
}

export function localDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export function ReasonDialog({
  title,
  children,
  action,
  busy,
  error,
  onClose,
  onSubmit,
}: {
  title: string;
  children?: ReactNode;
  action: string;
  busy: boolean;
  error: unknown;
  onClose: () => void;
  onSubmit: (reason: string) => void;
}) {
  const reference = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    reference.current?.showModal();
  }, []);
  return (
    <dialog
      ref={reference}
      className="dialog"
      aria-labelledby="dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onClose();
      }}
    >
      <form
        className="form-card"
        onSubmit={(event) => {
          event.preventDefault();
          const reason = String(
            new FormData(event.currentTarget).get("reason"),
          ).trim();
          if (reason) onSubmit(reason);
        }}
      >
        <h2 id="dialog-title">{title}</h2>
        {children}
        <label>
          Reason
          <textarea name="reason" required rows={3} maxLength={1000} />
        </label>
        {error != null ? <Failure error={error} /> : null}
        <div className="form-actions">
          <button
            className="button button-subtle"
            type="button"
            disabled={busy}
            onClick={onClose}
          >
            Close
          </button>
          <button className="button button-primary" disabled={busy}>
            {action}
          </button>
        </div>
      </form>
    </dialog>
  );
}
