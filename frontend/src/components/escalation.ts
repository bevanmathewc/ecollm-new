import type { EscalationSignal } from "../api/client";

const LABELS: Record<EscalationSignal, string> = {
  refusal: "local model refused or was unsure",
  cut_off: "local answer was cut off",
  too_short: "local answer was too short for the task",
  repetition: "local answer repeated itself",
  missing_code: "code was asked for but none came back",
  long_prompt: "prompt is very long for a small model",
};

export const HEURISTIC_NOTE =
  "Rule-based check, not a judgement of correctness: a confident but wrong answer is not detected.";

export function describeSignals(
  signals: readonly EscalationSignal[] | undefined,
): string {
  return (signals ?? []).map((signal) => LABELS[signal]).join("; ");
}
