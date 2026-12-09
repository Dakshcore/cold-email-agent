"use client";
import { useCallback, useEffect, useState } from "react";
import {
  getMailboxHealth, addMailbox, updateMailbox, deleteMailbox, testMailbox,
  getDomainProviders, getDomains, addDomain, updateDomain, checkDomain, applyCloudflare, deleteDomain,
  getDmarcSummary, uploadDmarc, errorMessage,
} from "@/lib/api";

const STATUS: Record<string, { mark: string; cls: string; word: string }> = {
  ok: { mark: "✓", cls: "text-green-700 bg-green-50 border-green-200", word: "OK" },
  warn: { mark: "!", cls: "text-amber-700 bg-amber-50 border-amber-200", word: "Check" },
  fail: { mark: "✕", cls: "text-red-700 bg-red-50 border-red-200", word: "Missing or wrong" },
};
const STATE_CLS: Record<string, string> = { healthy: "bg-green-100 text-green-800", bouncing: "bg-red-100 text-red-800", "landing in spam": "bg-amber-100 text-amber-800", "low open rate": "bg-amber-100 text-amber-800" };
const input = "border rounded px-3 py-2 w-full";
const button = "px-3 py-2 rounded bg-black text-white disabled:opacity-50";
const quiet = "px-3 py-1 rounded border text-sm hover:bg-gray-50 disabled:opacity-50";
const EMPTY_BOX = { email: "", smtp_host: "", smtp_port: 587, smtp_user: "", smtp_password: "", imap_host: "", imap_port: 993, daily_limit: 50, warmup_enabled: true };
const EMPTY_DOMAIN = { domain: "", primary_domain: "", provider: "google", dkim_value: "" };

export default function DeliverabilityPage() {
  const [health, setHealth] = useState<any>(null);
  const [domains, setDomains] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [dmarc, setDmarc] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [box, setBox] = useState<any>(EMPTY_BOX);
  const [dom, setDom] = useState<any>(EMPTY_DOMAIN);
  const [dkim, setDkim] = useState<Record<string, string>>({});
  const [cloudflare, setCloudflare] = useState<Record<string, any[]>>({});
  const [tests, setTests] = useState<Record<string, any>>({});

  const load = useCallback(async () => {
    try {
      const [h, d, p, r] = await Promise.all([getMailboxHealth(), getDomains(), getDomainProviders(), getDmarcSummary()]);
      setHealth(h.data); setDomains(d.data); setProviders(p.data); setDmarc(r.data);
    } catch (err) { setError(errorMessage(err, "Could not load deliverability data")); }
  }, []);
  useEffect(() => { load(); }, [load]);

  // Run one action, show what went wrong in words, and reload so the page never shows stale state.
  const run = async (key: string, action: () => Promise<any>, done = "") => {
    setBusy(key); setError(""); setNotice("");
    try { const out = await action(); if (done) setNotice(done); await load(); return out; }
    catch (err) { setError(errorMessage(err)); return null; }
    finally { setBusy(""); }
  };

  if (!health && !error) return <div>Loading...</div>;
  const rules = health?.rules;
  const mailboxes: any[] = health?.mailboxes || [];
  const provider = providers.find((p) => p.id === dom.provider);

  return (
    <div>
      <h1 className="text-3xl font-bold mb-2">Deliverability</h1>
      <p className="text-gray-600 mb-6">Whether your email reaches the inbox: sending domain setup, mailbox warmup and health.</p>
      {error && <p className="text-red-600 mb-4" role="alert">{error}</p>}
      {notice && <p className="text-green-700 mb-4" role="status">{notice}</p>}

      {/* ---------------------------------------------------------------- sending domains */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">Sending domain</h2>
        <p className="text-gray-600 mb-4">Send cold email from a separate domain, never from the one your company uses every day. If the outreach domain gets a bad reputation, your normal mail keeps arriving.</p>

        {domains.map((d) => (
          <div key={d.id} className="border rounded-lg p-4 mb-4">
            <div className="flex flex-wrap items-center gap-3 mb-3">
              <h3 className="font-bold text-lg">{d.domain}</h3>
              <span className="text-sm text-gray-500">{d.provider_label} · main domain {d.primary_domain}</span>
              {d.last_check && <span className={`text-sm px-2 py-0.5 rounded ${d.last_check.ready ? "bg-green-100 text-green-800" : "bg-red-100 text-red-800"}`}>{d.last_check.ready ? "Ready to send" : "Not ready"}</span>}
              <button className={`${quiet} ml-auto`} disabled={!!busy} onClick={() => run(`check-${d.id}`, () => checkDomain(d.id))}>{busy === `check-${d.id}` ? "Checking..." : "Check DNS now"}</button>
              {d.cloudflare_configured && <button className={quiet} disabled={!!busy} onClick={async () => { const out = await run(`cf-${d.id}`, () => applyCloudflare(d.id)); if (out) setCloudflare((c) => ({ ...c, [d.id]: out.data.results })); }}>{busy === `cf-${d.id}` ? "Working..." : "Create in Cloudflare"}</button>}
              <button className={`${quiet} text-red-700`} disabled={!!busy} onClick={() => { if (window.confirm(`Remove ${d.domain} from this page? Your DNS records are not touched.`)) run(`del-${d.id}`, () => deleteDomain(d.id)); }}>Remove</button>
            </div>
            {(d.warnings || []).map((w: string) => <p key={w} className="text-amber-700 text-sm mb-2">{w}</p>)}

            <p className="font-medium mb-1">Step 1. Add these records at your DNS provider</p>
            <div className="overflow-x-auto mb-3">
              <table className="w-full text-sm">
                <thead><tr className="text-left text-gray-500"><th className="pr-3 py-1">For</th><th className="pr-3">Type</th><th className="pr-3">Host</th><th>Value</th></tr></thead>
                <tbody>
                  {d.records.map((r: any, i: number) => (
                    <tr key={i} className="border-t align-top">
                      <td className="pr-3 py-2 font-medium">{r.purpose}</td><td className="pr-3 py-2">{r.type}</td><td className="pr-3 py-2 font-mono">{r.host}</td>
                      <td className="py-2">
                        {r.value ? <code className="break-all">{r.priority != null ? `${r.priority} ` : ""}{r.value}</code> : <span className="text-amber-700">Not known yet.</span>}
                        <p className="text-gray-500 text-xs mt-1">{r.note}</p>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex gap-2 mb-4">
              <input className={input} aria-label={`DKIM record value for ${d.domain}`} placeholder="Paste the DKIM record value from your mail provider (v=DKIM1; k=rsa; p=...)" value={dkim[d.id] ?? ""} onChange={(e) => setDkim({ ...dkim, [d.id]: e.target.value })} />
              <button className={button} disabled={!!busy || !(dkim[d.id] || "").trim()} onClick={() => run(`dkim-${d.id}`, () => updateDomain(d.id, { dkim_value: dkim[d.id] }), "DKIM value saved.").then(() => setDkim({ ...dkim, [d.id]: "" }))}>Save DKIM</button>
            </div>

            {(cloudflare[d.id] || []).length > 0 && (
              <ul className="text-sm mb-4">{cloudflare[d.id].map((r: any, i: number) => <li key={i}><span className="font-medium">{r.purpose}</span>: {r.action}. {r.detail}</li>)}</ul>
            )}

            <p className="font-medium mb-1">Step 2. Check what is live in DNS</p>
            {!d.last_check && <p className="text-gray-500 text-sm">Not checked yet. DNS changes can take up to an hour to show.</p>}
            {d.last_check && (
              <ul className="space-y-2">
                {d.last_check.items.map((it: any) => {
                  const s = STATUS[it.status] || STATUS.warn;
                  return (
                    <li key={it.name} className={`border rounded px-3 py-2 ${s.cls}`}>
                      <span className="font-bold mr-2" aria-hidden="true">{s.mark}</span><span className="font-medium">{it.name}</span><span className="sr-only"> {s.word}</span>
                      <span className="ml-2">{it.detail}</span>
                      {(it.found || []).map((f: string) => <code key={f} className="block text-xs mt-1 break-all opacity-80">{f}</code>)}
                    </li>
                  );
                })}
              </ul>
            )}
            {d.checked_at && <p className="text-gray-500 text-xs mt-2">Last checked {new Date(d.checked_at).toLocaleString()}</p>}
          </div>
        ))}

        <form className="grid grid-cols-1 md:grid-cols-2 gap-3" onSubmit={(e) => { e.preventDefault(); run("add-domain", () => addDomain({ ...dom, dkim_value: dom.dkim_value || null }), "Domain added. Add the records below, then check DNS.").then((out) => out && setDom(EMPTY_DOMAIN)); }}>
          <label className="text-sm">Your main domain<input className={input} required placeholder="acme.com" value={dom.primary_domain} onChange={(e) => setDom({ ...dom, primary_domain: e.target.value })} /></label>
          <label className="text-sm">Separate domain for outreach<input className={input} required placeholder="getacme.com" value={dom.domain} onChange={(e) => setDom({ ...dom, domain: e.target.value })} /></label>
          <label className="text-sm">Mail provider
            <select className={input} value={dom.provider} onChange={(e) => setDom({ ...dom, provider: e.target.value })}>{providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}</select>
          </label>
          <label className="text-sm">DKIM record value (you can add it later)<input className={input} placeholder="v=DKIM1; k=rsa; p=..." value={dom.dkim_value} onChange={(e) => setDom({ ...dom, dkim_value: e.target.value })} /></label>
          {provider && <p className="text-gray-500 text-sm md:col-span-2">Where to find the DKIM value: {provider.dkim_help}</p>}
          <div><button className={button} disabled={!!busy}>{busy === "add-domain" ? "Adding..." : "Add sending domain"}</button></div>
        </form>
      </section>

      {/* ---------------------------------------------------------------- mailboxes */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">Mailboxes</h2>
        {rules && <p className="text-gray-600 mb-4">A warming mailbox starts at {rules.warmup_start_per_day} emails a day and grows {rules.warmup_growth_percent}% a day up to its limit. Warmup mail goes out at random times, {rules.warmup_hours} {rules.warmup_timezone}, Monday to Friday. A bounce rate over {rules.max_bounce_rate}% pauses the warmup, and an open rate under {rules.min_open_rate}% slows the mailbox down. Figures cover the last 7 days. A campaign with auto-send on sends without review only from a mailbox with at least {rules.auto_send_min_sends} campaign emails sent and under {Math.round(rules.auto_send_max_bounce_rate * 1000) / 10}% of the latest of them bounced.</p>}
        {mailboxes.length === 0 && <p className="text-gray-500 mb-4">No mailboxes connected yet. Mail goes out through the account in your server settings.</p>}
        {mailboxes.length === 1 && health?.partners_configured === 0 && <p className="text-amber-700 mb-4">Warmup needs a second inbox to write to. Connect another mailbox, or set WARMUP_SEED_ADDRESSES.</p>}
        {mailboxes.length > 0 && (
          <div className="overflow-x-auto mb-6">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-gray-500"><th className="py-1 pr-3">Mailbox</th><th className="pr-3">Health</th><th className="pr-3">Today</th><th className="pr-3">Bounce rate</th><th className="pr-3">Open rate</th><th className="pr-3">Spam folder</th><th className="pr-3">Auto-send</th><th className="pr-3">Warmup</th><th></th></tr></thead>
              <tbody>
                {mailboxes.map((m) => (
                  <tr key={m.id} className="border-t align-top">
                    <td className="py-2 pr-3"><span className="font-medium">{m.email}</span>{!m.active && <span className="ml-2 text-xs text-gray-500">off</span>}
                      {tests[m.id] && <p className="text-xs text-gray-600 mt-1">SMTP {tests[m.id].smtp} · IMAP {tests[m.id].imap}{tests[m.id].junk_folder ? ` · spam folder "${tests[m.id].junk_folder}"` : ""}</p>}</td>
                    <td className="pr-3 py-2"><span className="font-bold">{m.live_score}</span><span className={`ml-2 text-xs px-2 py-0.5 rounded ${STATE_CLS[m.state] || "bg-gray-100"}`}>{m.state}</span>
                      {m.throttle < 1 && <p className="text-xs text-amber-700 mt-1">Slowed to {Math.round(m.throttle * 100)}% of normal volume</p>}</td>
                    <td className="pr-3 py-2">{m.sent_today} of {m.todays_limit}<p className="text-xs text-gray-500">limit {m.daily_limit}</p></td>
                    <td className="pr-3 py-2">{m.bounce_rate}%<p className="text-xs text-gray-500">{m.hard_bounces} hard, {m.soft_bounces} soft of {m.attempts}</p></td>
                    <td className="pr-3 py-2">{m.delivered ? `${m.open_rate}%` : "no data"}<p className="text-xs text-gray-500">{m.opened} of {m.delivered}</p></td>
                    <td className="pr-3 py-2">{m.placements_checked ? `${m.spam_rate}%` : "no data"}<p className="text-xs text-gray-500">{m.spam} of {m.placements_checked} warmup emails</p></td>
                    <td className="pr-3 py-2">{m.trust?.trusted ? <span className="text-green-700 font-medium">Allowed</span> : <span className="text-gray-700">Review first</span>}
                      {m.trust && <p className="text-xs text-gray-500">{m.trust.trusted ? `${m.trust.sent} sends, ${Math.round(m.trust.bounce_rate * 1000) / 10}% bounced` : m.trust.reason}</p>}</td>
                    <td className="pr-3 py-2">
                      {m.warmup_paused_reason ? <><span className="text-red-700 font-medium">Paused</span><p className="text-xs text-red-700">{m.warmup_paused_reason}</p></>
                        : m.warmup_enabled ? <>Day {m.warmup_day}<p className="text-xs text-gray-500">{m.warmup_target_today} warmup emails today</p></> : <span className="text-gray-500">Off</span>}
                    </td>
                    <td className="py-2 space-x-2 whitespace-nowrap">
                      {m.warmup_paused_reason && <button className={quiet} disabled={!!busy} onClick={() => run(`resume-${m.id}`, () => updateMailbox(m.id, { resume_warmup: true }), "Warmup resumed.")}>Resume</button>}
                      <button className={quiet} disabled={!!busy} onClick={() => run(`warm-${m.id}`, () => updateMailbox(m.id, { warmup_enabled: !m.warmup_enabled }))}>{m.warmup_enabled ? "Stop warmup" : "Start warmup"}</button>
                      <button className={quiet} disabled={!!busy} onClick={async () => { const out = await run(`test-${m.id}`, () => testMailbox(m.id)); if (out) setTests((t) => ({ ...t, [m.id]: out.data })); }}>{busy === `test-${m.id}` ? "Testing..." : "Test login"}</button>
                      <button className={`${quiet} text-red-700`} disabled={!!busy} onClick={() => { if (window.confirm(`Disconnect ${m.email}? Its warmup history is deleted.`)) run(`rm-${m.id}`, () => deleteMailbox(m.id)); }}>Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h3 className="font-bold mb-2">Connect a mailbox</h3>
        <form className="grid grid-cols-1 md:grid-cols-3 gap-3" onSubmit={(e) => { e.preventDefault(); run("add-box", () => addMailbox(box), "Mailbox connected.").then((out) => out && setBox(EMPTY_BOX)); }}>
          <label className="text-sm">Email address<input className={input} type="email" required value={box.email} onChange={(e) => setBox({ ...box, email: e.target.value, smtp_user: box.smtp_user || e.target.value })} /></label>
          <label className="text-sm">Login name<input className={input} required autoComplete="off" value={box.smtp_user} onChange={(e) => setBox({ ...box, smtp_user: e.target.value })} /></label>
          <label className="text-sm">App password<input className={input} type="password" required autoComplete="new-password" value={box.smtp_password} onChange={(e) => setBox({ ...box, smtp_password: e.target.value })} /></label>
          <label className="text-sm">SMTP server<input className={input} required placeholder="smtp.gmail.com" value={box.smtp_host} onChange={(e) => setBox({ ...box, smtp_host: e.target.value })} /></label>
          <label className="text-sm">SMTP port<input className={input} type="number" min={1} max={65535} required value={box.smtp_port} onChange={(e) => setBox({ ...box, smtp_port: Number(e.target.value) })} /></label>
          <label className="text-sm">Daily limit<input className={input} type="number" min={1} max={500} required value={box.daily_limit} onChange={(e) => setBox({ ...box, daily_limit: Number(e.target.value) })} /></label>
          <label className="text-sm">IMAP server<input className={input} required placeholder="imap.gmail.com" value={box.imap_host} onChange={(e) => setBox({ ...box, imap_host: e.target.value })} /></label>
          <label className="text-sm">IMAP port<input className={input} type="number" min={1} max={65535} required value={box.imap_port} onChange={(e) => setBox({ ...box, imap_port: Number(e.target.value) })} /></label>
          <label className="text-sm flex items-center gap-2 mt-6"><input type="checkbox" checked={box.warmup_enabled} onChange={(e) => setBox({ ...box, warmup_enabled: e.target.checked })} />Warm this mailbox up first</label>
          <div><button className={button} disabled={!!busy}>{busy === "add-box" ? "Connecting..." : "Connect mailbox"}</button></div>
        </form>
      </section>

      {/* ---------------------------------------------------------------- DMARC */}
      <section className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold mb-1">DMARC reports</h2>
        <p className="text-gray-600 mb-4">Mail providers send a daily report to the address in your DMARC record. It shows how much mail they saw from your domain and how much passed. Reports that arrive in the reply inbox are read on their own. You can also upload one here (.xml, .gz or .zip).</p>
        {dmarc.length === 0 && <p className="text-gray-500 mb-4">No reports in the last 30 days.</p>}
        {dmarc.length > 0 && (
          <table className="w-full text-sm mb-4">
            <thead><tr className="text-left text-gray-500"><th className="py-1">Domain</th><th>Reports</th><th>Messages</th><th>Passed</th><th>Failed</th><th>Pass rate</th></tr></thead>
            <tbody>{dmarc.map((r) => <tr key={r.domain} className="border-t"><td className="py-2 font-medium">{r.domain}</td><td>{r.reports}</td><td>{r.messages}</td><td>{r.passed}</td><td>{r.failed}</td><td className={r.failed ? "text-amber-700" : "text-green-700"}>{r.pass_rate}%</td></tr>)}</tbody>
          </table>
        )}
        <label className="text-sm">Upload a report
          <input className="block mt-1" type="file" accept=".xml,.gz,.zip" disabled={!!busy} onChange={async (e) => {
            const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
            const out = await run("dmarc", () => uploadDmarc(file));
            if (out) setNotice(out.data.stored ? `Report from ${out.data.org_name} for ${out.data.domain} added: ${out.data.passed} of ${out.data.messages} messages passed.` : "That report was already here.");
          }} />
        </label>
      </section>
    </div>
  );
}
