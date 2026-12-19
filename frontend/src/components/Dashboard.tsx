import { useCallback, useEffect, useRef, useState } from "react";
import type { ChatApi, TelemetrySummary } from "../api/client";

type Status = "idle" | "loading" | "refreshing" | "error" | "ready";

export function Dashboard({
  api,
  connection,
  onOpenPrivacy,
}: {
  api: ChatApi;
  onOpenPrivacy?: () => void;
  connection: "checking" | "ready" | "offline";
}) {
  const [summary, setSummary] = useState<TelemetrySummary | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [notice, setNotice] = useState("");
  const [clearing, setClearing] = useState(false);
  const mounted = useRef(true);

  const load = useCallback(async () => {
    if (connection !== "ready") return;
    setStatus((previous) => (previous === "ready" ? "refreshing" : "loading"));
    try {
      const data = await api.getTelemetry();
      if (mounted.current) {
        setSummary(data);
        setStatus("ready");
      }
    } catch {
      if (mounted.current) {
        setStatus("error");
      }
    }
  }, [api, connection]);

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  async function reset() {
    if (clearing) return;
    setClearing(true);
    setNotice("");
    try {
      const removed = await api.clearTelemetry();
      if (mounted.current) {
        setNotice(
          removed > 0
            ? `Cleared ${removed} telemetry records.`
            : "Telemetry already empty.",
        );
      }
      await load();
    } catch {
      if (mounted.current) setNotice("Could not clear telemetry.");
    } finally {
      if (mounted.current) setClearing(false);
    }
  }

  if (connection !== "ready") return null;
  if (status === "loading") {
    return (
      <section className="dashboard-panel" aria-busy="true">
        <span className="eyebrow">Telemetry</span>
        <p className="field-note">Loading…</p>
      </section>
    );
  }
  if (status === "error" || !summary) {
    return (
      <section className="dashboard-panel">
        <span className="eyebrow">Telemetry</span>
        <p className="field-note">Could not load telemetry.</p>
      </section>
    );
  }
  if (!summary.enabled) {
    return (
      <section className="dashboard-panel">
        <span className="eyebrow">Telemetry</span>
        <p className="field-note">
          Opt in via <strong>persistent analytics</strong> to see route, latency
          and cache numbers over your recent chats. Nothing is sent off-device.
        </p>
        {onOpenPrivacy && (
          <button className="quiet small" onClick={onOpenPrivacy}>
            Open privacy settings
          </button>
        )}
      </section>
    );
  }
  return (
    <>
      <Savings summary={summary} />
      <section className="dashboard-panel">
        <span className="eyebrow">Telemetry</span>
        <p className="field-note">
          {summary.sample_count} records (retention {summary.retention_days}{" "}
          days).
          {summary.sample_count < summary.suppression_threshold
            ? ` Latency/cache rates suppressed below ${summary.suppression_threshold} samples.`
            : ""}
        </p>
        <dl className="dashboard-grid">
          <div>
            <dt>Route mix</dt>
            <dd>{formatCounts(summary.route_counts)}</dd>
          </div>
          <div>
            <dt>Outcomes</dt>
            <dd>{formatCounts(summary.outcome_counts)}</dd>
          </div>
          <div>
            <dt>Router</dt>
            <dd>{formatCounts(summary.router_type_counts)}</dd>
          </div>
          <div>
            <dt>Median latency</dt>
            <dd>{formatLatency(summary.latency_overall?.median_ms)}</dd>
          </div>
          <div>
            <dt>P90 latency</dt>
            <dd>{formatLatency(summary.latency_overall?.p90_ms)}</dd>
          </div>
          <div>
            <dt>Cache hit rate</dt>
            <dd>
              {summary.cache.hit_rate == null
                ? "—"
                : `${(summary.cache.hit_rate * 100).toFixed(1)}%`}
            </dd>
          </div>
        </dl>
        {summary.model_usage.length > 0 && (
          <ul className="model-usage">
            {summary.model_usage.map((row) => (
              <li key={`${row.model_id}@${row.model_version}`}>
                {row.model_id}
                <span className="meta">{` × ${row.count}`}</span>
              </li>
            ))}
          </ul>
        )}
        <button
          className="quiet small"
          onClick={() => void reset()}
          disabled={clearing}
        >
          {clearing ? "Clearing…" : "Reset telemetry"}
        </button>
        {notice && (
          <p className="settings-notice" role="status">
            {notice}
          </p>
        )}
      </section>
    </>
  );
}

const PRICE_KEY = "ecolm.cloudPricePerMillion";
type Price = { input: string; output: string };

function loadPrice(): Price {
  try {
    const raw = window.localStorage.getItem(PRICE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<Price>) : {};
    return {
      input: typeof parsed.input === "string" ? parsed.input : "",
      output: typeof parsed.output === "string" ? parsed.output : "",
    };
  } catch {
    return { input: "", output: "" };
  }
}

function rate(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

const fmt = new Intl.NumberFormat();
const SIGNAL_LABELS: Record<string, string> = {
  refusal: "Refused or unsure",
  cut_off: "Cut off",
  too_short: "Too short",
  repetition: "Repeated itself",
  missing_code: "No code returned",
  long_prompt: "Very long prompt",
  user_requested: "Escalated by you",
};

/** Estimated cloud tokens avoided. Counts only; no prompt or answer text is involved. */
function Savings({ summary }: { summary: TelemetrySummary }) {
  const [price, setPrice] = useState<Price>(loadPrice);
  const tokens = summary.tokens;
  if (!tokens) return null;
  const avoidedIn = tokens.local_input_tokens;
  const avoidedOut = tokens.local_output_tokens;
  const answered = tokens.local_requests + tokens.cloud_requests;
  const localShare = answered ? tokens.local_requests / answered : null;
  const inRate = rate(price.input);
  const outRate = rate(price.output);
  const saved =
    inRate !== null && outRate !== null
      ? (avoidedIn * inRate + avoidedOut * outRate) / 1_000_000
      : null;
  const spent =
    inRate !== null && outRate !== null
      ? (tokens.cloud_input_tokens * inRate +
          tokens.cloud_output_tokens * outRate) /
        1_000_000
      : null;

  function update(field: keyof Price, value: string) {
    const next = { ...price, [field]: value };
    setPrice(next);
    try {
      window.localStorage.setItem(PRICE_KEY, JSON.stringify(next));
    } catch {
      /* Storage unavailable: the estimate still works for this view. */
    }
  }

  const byUser = tokens.local_requests_escalated_by_user ?? 0;
  const signals = [
    ...Object.entries(summary.escalation_signal_counts ?? {}),
    ...(byUser > 0 ? [["user_requested", byUser] as [string, number]] : []),
  ].sort((a, b) => b[1] - a[1]);
  const maxSignal = Math.max(1, ...signals.map(([, count]) => count));
  const days = (summary.daily_routes ?? []).slice(-14);
  const maxDay = Math.max(1, ...days.map((day) => day.local + day.cloud));

  return (
    <section className="dashboard-panel savings">
      <span className="eyebrow">Cloud tokens saved (estimate)</span>
      <div className="stat-row">
        <div className="stat-tile">
          <span className="stat-label">Answered on this device</span>
          <span className="stat-value">
            {fmt.format(tokens.local_requests)}
          </span>
          <span className="stat-sub">
            {localShare === null
              ? "no answers yet"
              : `${Math.round(localShare * 100)}% of answers`}
          </span>
        </div>
        <div className="stat-tile">
          <span className="stat-label">Cloud tokens avoided</span>
          <span className="stat-value">
            {fmt.format(avoidedIn + avoidedOut)}
          </span>
          <span className="stat-sub">
            {fmt.format(avoidedIn)} in · {fmt.format(avoidedOut)} out
          </span>
        </div>
        <div className="stat-tile">
          <span className="stat-label">Estimated money saved</span>
          <span className="stat-value">
            {saved === null ? "—" : `$${saved.toFixed(4)}`}
          </span>
          <span className="stat-sub">
            {saved === null ? "set a cloud price below" : "at the price below"}
          </span>
        </div>
        <div className="stat-tile">
          <span className="stat-label">Cloud tokens used</span>
          <span className="stat-value">
            {fmt.format(tokens.cloud_input_tokens + tokens.cloud_output_tokens)}
          </span>
          <span className="stat-sub">
            {fmt.format(tokens.cloud_requests)} cloud answers
            {spent === null ? "" : ` · $${spent.toFixed(4)}`}
          </span>
        </div>
      </div>

      <div className="price-row">
        <label>
          Cloud price, USD per 1M input tokens
          <input
            inputMode="decimal"
            value={price.input}
            onChange={(event) => update("input", event.target.value)}
            placeholder="e.g. 0.15"
          />
        </label>
        <label>
          USD per 1M output tokens
          <input
            inputMode="decimal"
            value={price.output}
            onChange={(event) => update("output", event.target.value)}
            placeholder="e.g. 0.60"
          />
        </label>
      </div>
      <p className="field-note">
        Estimate: assumes a cloud model would use about as many tokens as the
        local model did. Tokenizers differ, so treat this as approximate. Token
        counts come from the runtimes; the price is yours to enter and is kept
        only in this browser.
        {byUser > 0 &&
          ` ${byUser} local ${byUser === 1 ? "answer" : "answers"} you escalated to cloud left out: nothing was saved.`}
        {tokens.local_requests_without_counts > 0 &&
          ` ${tokens.local_requests_without_counts} local ${tokens.local_requests_without_counts === 1 ? "answer" : "answers"} without token counts (for example cache hits) not included.`}
      </p>

      {days.length > 0 && (
        <figure className="mini-chart">
          <figcaption>
            Answers per day
            <span className="legend">
              <span className="swatch swatch-local" /> Local
              <span className="swatch swatch-cloud" /> Cloud
            </span>
          </figcaption>
          <div className="day-bars" role="list">
            {days.map((day) => (
              <div
                key={day.day}
                className="day"
                role="listitem"
                title={`${day.day}: ${day.local} local, ${day.cloud} cloud`}
                aria-label={`${day.day}: ${day.local} local, ${day.cloud} cloud`}
              >
                <div className="day-stack">
                  {day.cloud > 0 && (
                    <span
                      className="seg seg-cloud"
                      style={{ height: `${(day.cloud / maxDay) * 100}%` }}
                    />
                  )}
                  {day.local > 0 && (
                    <span
                      className="seg seg-local"
                      style={{ height: `${(day.local / maxDay) * 100}%` }}
                    />
                  )}
                </div>
                <span className="day-label">{day.day.slice(5)}</span>
              </div>
            ))}
          </div>
        </figure>
      )}

      <figure className="mini-chart">
        <figcaption>Why answers were escalated or flagged</figcaption>
        {signals.length === 0 ? (
          <p className="field-note">No escalations yet.</p>
        ) : (
          <ul className="hbars">
            {signals.map(([signal, count]) => (
              <li
                key={signal}
                title={`${SIGNAL_LABELS[signal] ?? signal}: ${count}`}
              >
                <span className="hbar-label">
                  {SIGNAL_LABELS[signal] ?? signal}
                </span>
                <span className="hbar-track">
                  <span
                    className="hbar"
                    style={{ width: `${(count / maxSignal) * 100}%` }}
                  />
                </span>
                <span className="hbar-value">{count}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="field-note">
          Rule-based checks and your own escalations, not judgements of
          correctness.
        </p>
      </figure>
    </section>
  );
}

function formatCounts(counts: Record<string, number>): string {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) return "—";
  return entries.map(([key, value]) => `${key} (${value})`).join(", ");
}

function formatLatency(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${Math.round(value)} ms`;
}
