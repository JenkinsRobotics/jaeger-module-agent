/** Standing "Always allow" rules, with the control to revoke each one. */
import { useEffect, useState } from "react";
import { api } from "../api";
type Rule = { id: string; pattern: string; label: string; created_at: number };
export function PermissionRules() {
  const [rules, setRules] = useState<Rule[]>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const load = () =>
    api<{ rules: Rule[] }>("/api/permissions/rules").then((s) =>
      setRules(s.rules),
    );
  useEffect(() => {
    load().catch((e) => setError(String(e)));
  }, []);
  async function revoke(id: string) {
    setBusy(true);
    setError("");
    try {
      await api("/api/permissions/rules/revoke", { id });
    } catch (e) {
      setError(String(e));
    } finally {
      await load().catch((e) => setError(String(e)));
      setBusy(false);
    }
  }
  return (
    <section className="settings-section">
      <h2>Always allowed</h2>
      <p>
        Actions you chose to always allow run without asking. Destructive
        commands, chained commands and anything touching stored secrets are
        asked every time regardless.
      </p>
      {error && <p role="alert">{error}</p>}
      {rules?.map((rule) => (
        <div className="setting-row" key={rule.id}>
          <span title={rule.pattern}>{rule.label || rule.pattern}</span>
          <button disabled={busy} onClick={() => void revoke(rule.id)}>
            Revoke
          </button>
        </div>
      ))}
      {rules && !rules.length && <p>Nothing is always allowed.</p>}
    </section>
  );
}
