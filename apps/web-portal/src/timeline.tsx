import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "./api";
import { Badge, Empty, Failure, localDate } from "./components";
import { can, useSession } from "./session";

export type ExecutionStateUpdate = { state: string; revision: number };
type Frame = {
  seq: number;
  kind: string;
  timestamp: string;
  payload: Record<string, unknown>;
};
const names: Record<string, string> = {
  "execution.state": "Execution state",
  "execution.result": "Result",
  "tool.decision": "Tool decision",
  "tool.dispatch": "Tool dispatch",
  "tool.reconciled": "Reconciled",
  "approval.updated": "Approval",
};
const terminal = new Set(["SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT"]);

function frameOf(id: string, raw: string): Frame | undefined {
  const lines = raw.split("\n");
  const data = lines.find((line) => line.startsWith("data: "))?.slice(6);
  const kind = lines.find((line) => line.startsWith("event: "))?.slice(7);
  if (!data || !kind || !(kind in names)) return;
  try {
    const frame: unknown = JSON.parse(data);
    if (
      frame &&
      typeof frame === "object" &&
      "execution_id" in frame &&
      frame.execution_id === id &&
      "seq" in frame &&
      typeof frame.seq === "number" &&
      Number.isSafeInteger(frame.seq) &&
      "timestamp" in frame &&
      typeof frame.timestamp === "string" &&
      !Number.isNaN(Date.parse(frame.timestamp)) &&
      "payload" in frame &&
      frame.payload &&
      typeof frame.payload === "object" &&
      !Array.isArray(frame.payload)
    ) {
      return {
        seq: frame.seq,
        kind,
        timestamp: frame.timestamp,
        payload: frame.payload as Record<string, unknown>,
      };
    }
  } catch {
    /* A malformed frame has no authority over the timeline. */
  }
}

export function Timeline({
  id,
  onUpdate,
}: {
  id: string;
  onUpdate: (update?: ExecutionStateUpdate) => void;
}) {
  const { team } = useSession();
  const [events, display] = useState<Frame[]>([]);
  const [connection, setConnection] = useState("Connecting…");
  const [error, report] = useState<Error>();
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const stop = new AbortController();
    let cursor = 0;
    let done = false;
    let retryTimer: number | undefined;
    let wake: (() => void) | undefined;
    let stream: AbortController | undefined;
    const interrupt = () => {
      if (!done) {
        setConnection("Reconnecting…");
        stream?.abort();
      }
    };
    window.addEventListener("offline", interrupt);
    display([]);
    report(undefined);
    async function watch() {
      while (!stop.signal.aborted && !done) {
        try {
          if (!navigator.onLine) throw new Error("Offline.");
          stream = new AbortController();
          const headers = cursor
            ? { "Last-Event-ID": String(cursor) }
            : undefined;
          const response = await fetch(
            `/api/v1/executions/${encodeURIComponent(id)}/events`,
            {
              credentials: "same-origin",
              headers,
              signal: AbortSignal.any([stop.signal, stream.signal]),
            },
          );
          if ([401, 403, 404].includes(response.status)) {
            report(
              new ApiError(
                response.status,
                "The timeline session or team access expired.",
              ),
            );
            setConnection("Disconnected");
            return;
          }
          if (response.status === 410) {
            cursor = 0;
            display([]);
            onUpdate();
            continue;
          }
          if (!response.ok || !response.body)
            throw new Error("Event stream unavailable.");
          setConnection("Connected");
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          try {
            for (;;) {
              const chunk = await reader.read();
              if (chunk.done) break;
              buffer += decoder.decode(chunk.value, { stream: true });
              const pieces = buffer.split("\n\n");
              buffer = pieces.pop() ?? "";
              if (buffer.length > 65536)
                throw new Error("Event frame too large.");
              for (const piece of pieces) {
                const frame = frameOf(id, piece);
                if (!frame || frame.seq <= cursor) continue;
                cursor = frame.seq;
                display((previous) => [...previous.slice(-399), frame]);
                if (
                  frame.kind === "execution.state" &&
                  typeof frame.payload.state === "string"
                ) {
                  const revision = frame.payload.revision;
                  if (
                    typeof revision === "number" &&
                    Number.isSafeInteger(revision)
                  ) {
                    onUpdate({ state: frame.payload.state, revision });
                  }
                  if (terminal.has(frame.payload.state)) {
                    done = true;
                    onUpdate();
                  }
                }
              }
            }
          } finally {
            await reader.cancel().catch(() => undefined);
          }
        } catch {
          if (stop.signal.aborted) return;
        }
        if (!stop.signal.aborted && !done) {
          setConnection("Reconnecting…");
          await new Promise<void>((resolve) => {
            wake = resolve;
            retryTimer = window.setTimeout(resolve, 1000);
          });
        }
      }
      if (done && !stop.signal.aborted) setConnection("Complete");
    }
    void watch();
    return () => {
      stop.abort();
      window.removeEventListener("offline", interrupt);
      window.clearTimeout(retryTimer);
      wake?.();
    };
  }, [id, onUpdate, attempt]);
  return (
    <section className="card">
      <header className="panel-heading">
        <h2>Timeline</h2>
        <span className="stream-status" role="status">
          {connection}
        </span>
      </header>
      {error && (
        <div>
          <Failure error={error} />
          <button
            className="button button-subtle"
            onClick={() => retry((value) => value + 1)}
          >
            Reconnect
          </button>
        </div>
      )}
      {events.length ? (
        <ol className="timeline">
          {events.map(({ seq, kind, timestamp, payload }) => {
            const state = payload.state ?? payload.decision ?? payload.outcome;
            const approval = payload.approval_id;
            return (
              <li key={seq}>
                <div>
                  <strong>{names[kind]}</strong>
                  {typeof state === "string" && <Badge state={state} />}
                </div>
                <time dateTime={timestamp}>{localDate(timestamp)}</time>
                {typeof payload.reason_code === "string" && (
                  <small>{payload.reason_code.replaceAll("_", " ")}</small>
                )}
                {can(team, "approver", "auditor") &&
                  typeof approval === "string" &&
                  /^[0-9a-f-]{36}$/.test(approval) && (
                    <Link className="text-link" to={`/approvals/${approval}`}>
                      Open approval
                    </Link>
                  )}
              </li>
            );
          })}
        </ol>
      ) : (
        <Empty>Execution events will appear here.</Empty>
      )}
    </section>
  );
}
