"use client";
import { useCallback, useEffect, useState } from "react";
import {
  getSuppressions, addSuppression, removeSuppression, checkSuppression,
  getAuditEvents, verifyAudit, downloadAudit, getCountryRules, recheckCompliance, errorMessage,
} from "@/lib/api";

const input = "border rounded px-3 py-2";
const button = "px-3 py-2 rounded bg-black text-white disabled:opacity-50";
const quiet = "px-3 py-1 rounded border text-sm hover:bg-gray-50 disabled:opacity-50";
// Entries added by the system. The API refuses to remove them.
const AUTOMATIC = ["unsubscribe", "reply", "bounce"];
const BASIS: Record<string, string> = {
  opt_out: "Allowed until they opt out", corporate: "Corporate subscribers only", published: "Address published, message fits their role",
  role: "Must relate to their job", consent: "Recorded consent needed",
};

const when = (iso: string) => new Date(iso).toLocaleString();
const describe = (detail: Record<string, any>) =>
  Object.entries(detail || {}).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("; ");

export default function CompliancePage() {
  const [rules, setRules] = useState<any>(null);
  const [entries, setEntries] = useState<any[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const [probe, setProbe] = useState("");
  const [probeResult, setProbeResult] = useState<any>(null);
  const [filter, setFilter] = useState("");
  const [check, setCheck] = useState<any>(null);

  const loadEvents = useCallback(async (email = "") => {
    const r = await getAuditEvents(email); setEvents(r.data);
  }, []);
  const load = useCallback(async () => {
    try {
      const [r, s] = await Promise.all([getCountryRules(), getSuppressions()]);
      setRules(r.data); setEntries(s.data); await loadEvents(filter.trim());
    } catch (err) { setError(errorMessage(err, "Could not load compliance data")); }
  }, [loadEvents, filter]);
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (key: string, action: () => Promise<any>, done = "") => {
    setBusy(key); setError(""); setNotice("");
    try { const out = await action(); if (done) setNotice(done); await load(); return out; }
    catch (err) { setError(errorMessage(err)); return null; }
    finally { setBusy(""); }
  };

  if (!rules && !error) return <div>Loading...</div>;

  return (
    <div>
      <h1 className="text-3xl font-bold mb-2">Compliance</h1>
      <p className="text-gray-600 mb-6">Who must never be emailed, which country rules apply, and the record of every import, email, opt-out and bounce.</p>
      {error && <p className="text-red-600 mb-4" role="alert">{error}</p>}
      {notice && <p className="text-green-700 mb-4" role="status">{notice}</p>}

      {/* ---------------------------------------------------------------- suppression list */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">Suppression list</h2>
        <p className="text-gray-600 mb-4">
          Checked when a campaign picks leads and again just before each email goes out. A domain also covers its subdomains.
          Opt-outs and bounces are added on their own, apply to every workspace and cannot be removed.
        </p>
        <form className="flex flex-wrap gap-2 mb-4" onSubmit={(e) => {
          e.preventDefault();
          run("add", () => addSuppression(value.trim(), note.trim()), `Added ${value.trim()}`).then((out) => { if (out) { setValue(""); setNote(""); } });
        }}>
          <input className={`${input} flex-1 min-w-[14rem]`} placeholder="someone@acme.io or acme.io" value={value} onChange={(e) => setValue(e.target.value)} aria-label="Address or domain" />
          <input className={`${input} flex-1 min-w-[14rem]`} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
          <button className={button} disabled={!value.trim() || busy === "add"}>Add</button>
        </form>
        <form className="flex flex-wrap gap-2 mb-4 items-center" onSubmit={async (e) => {
          e.preventDefault(); setError("");
          try { setProbeResult((await checkSuppression(probe.trim())).data); } catch (err) { setError(errorMessage(err)); }
        }}>
          <input className={`${input} flex-1 min-w-[14rem]`} placeholder="Check an address" value={probe} onChange={(e) => setProbe(e.target.value)} aria-label="Address to check" />
          <button className={quiet} disabled={!probe.trim()}>Check</button>
          {probeResult && (probeResult.suppressed
            ? <span className="text-red-700">{probeResult.address} is blocked by {probeResult.by.value} ({probeResult.by.reason})</span>
            : <span className="text-green-700">{probeResult.address} is not suppressed</span>)}
        </form>
        {entries.length === 0 ? <p className="text-gray-500">No entries in this workspace yet.</p> : (
          <table className="w-full text-sm">
            <thead><tr className="text-left border-b"><th className="py-2">Entry</th><th>Type</th><th>Reason</th><th>Scope</th><th>Note</th><th>Added</th><th></th></tr></thead>
            <tbody>
              {entries.map((s) => (
                <tr key={s.id} className="border-b">
                  <td className="py-2 font-mono">{s.value}</td><td>{s.kind}</td><td>{s.reason}</td>
                  <td>{s.applies_to_all ? "All workspaces" : "This workspace"}</td><td>{s.note || ""}</td><td>{when(s.created_at)}</td>
                  <td className="text-right">
                    {!AUTOMATIC.includes(s.reason) && (
                      <button className={quiet} disabled={busy === s.id} onClick={() => run(s.id, () => removeSuppression(s.id), `Removed ${s.value}`)}>Remove</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* ---------------------------------------------------------------- country rules */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">Country rules</h2>
        <p className="text-gray-600 mb-4">
          Each lead&apos;s country comes from the import file, then the email domain, then its time zone, then DEFAULT_COUNTRY
          ({rules?.default_country || "not set"}). Countries not listed: {rules?.unlisted_country_rule === "refuse" ? "refused" : `treated as ${rules?.unlisted_country_rule}`}.
          Opt-outs here take effect at once, whatever the law allows. A summary of each law, not legal advice.
        </p>
        <table className="w-full text-sm mb-4">
          <thead><tr className="text-left border-b"><th className="py-2">Country</th><th>Law</th><th>First email allowed when</th><th>Opt-out within</th><th>Source</th></tr></thead>
          <tbody>
            {(rules?.rules || []).map((r: any) => (
              <tr key={r.country} className="border-b align-top">
                <td className="py-2 font-mono">{r.country}</td><td>{r.law}</td><td>{BASIS[r.basis] || r.basis}</td>
                <td>{r.opt_out_days ? `${r.opt_out_days} business days` : "No number in the law"}</td>
                <td>{r.source}{r.checked_against_primary_source ? "" : " (secondary source)"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <button className={quiet} disabled={busy === "recheck"} onClick={async () => {
          const out = await run("recheck", recheckCompliance);
          if (out) setNotice(`Checked ${out.data.leads} leads: ${out.data.changed} changed, ${out.data.refused} cannot be emailed yet.`);
        }}>Check every lead again</button>
      </section>

      {/* ---------------------------------------------------------------- audit record */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">Consent and contact record</h2>
        <p className="text-gray-600 mb-4">
          Rows are only ever added. Each row&apos;s hash covers the row before it, so a changed or deleted row shows up when you verify.
        </p>
        <div className="flex flex-wrap gap-2 mb-4 items-center">
          <button className={quiet} disabled={busy === "verify"} onClick={async () => {
            setBusy("verify"); setError("");
            try { setCheck((await verifyAudit()).data); } catch (err) { setError(errorMessage(err)); } finally { setBusy(""); }
          }}>Verify</button>
          <button className={quiet} disabled={busy === "csv"} onClick={() => run("csv", () => downloadAudit("csv", filter.trim()))}>Export CSV</button>
          <button className={quiet} disabled={busy === "pdf"} onClick={() => run("pdf", () => downloadAudit("pdf", filter.trim()))}>Export PDF</button>
          <form className="flex gap-2 ml-auto" onSubmit={async (e) => {
            e.preventDefault(); setError("");
            try { await loadEvents(filter.trim()); } catch (err) { setError(errorMessage(err)); }
          }}>
            <input className={input} placeholder="One address" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by address" />
            <button className={quiet}>Show</button>
          </form>
        </div>
        {check && (
          <div className={`border rounded p-3 mb-4 ${check.ok && !check.sends_after_opt_out.length ? "bg-green-50 border-green-200" : "bg-red-50 border-red-200"}`} role="status">
            {check.ok ? `Chain intact over ${check.events} events.` : `Chain broken at event ${check.first_bad_id}: ${check.problem}.`}{" "}
            {check.sends_after_opt_out.length === 0 ? "No email went to an address after it opted out."
              : `${check.sends_after_opt_out.length} emails went out after an opt-out: events ${check.sends_after_opt_out.map((s: any) => s.event_id).join(", ")}.`}
          </div>
        )}
        {events.length === 0 ? <p className="text-gray-500">No events yet.</p> : (
          <table className="w-full text-sm">
            <thead><tr className="text-left border-b"><th className="py-2">#</th><th>Time</th><th>Event</th><th>Email</th><th>Detail</th></tr></thead>
            <tbody>
              {events.map((e) => (
                <tr key={e.id} className="border-b align-top">
                  <td className="py-2">{e.id}</td><td className="whitespace-nowrap pr-2">{when(e.created_at)}</td><td>{e.kind}</td>
                  <td className="pr-2">{e.email || ""}</td><td className="break-all">{describe(e.detail)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
