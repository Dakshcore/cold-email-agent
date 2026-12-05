"use client";
import { useState } from "react";
import { createCampaign, triggerCampaign, updateCampaign, startAbTest, getAbTest, errorMessage } from "@/lib/api";

type Step = { type: string; delay_days: number; body_template: string };
// Each follow-up has one job. The writer is told which.
const STEP_TYPES: Record<string, string> = {
  value: "Value: something useful for them",
  proof: "Proof: a result or example",
  question: "Question: one line they can answer",
  breakup: "Breakup: the last email",
};

export default function CampaignsPage() {
  const [name, setName] = useState(""); const [subject, setSubject] = useState("");
  const [body, setBody] = useState(""); const [senderName, setSenderName] = useState("");
  const [senderEmail, setSenderEmail] = useState(""); const [campaignId, setCampaignId] = useState("");
  const [steps, setSteps] = useState<Step[]>([]);
  const [window, setWindow] = useState("9-17"); const [zone, setZone] = useState("UTC");
  const [subjectB, setSubjectB] = useState(""); const [test, setTest] = useState<any>(null);
  const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const [autoSend, setAutoSend] = useState(false);
  const setStep = (i: number, change: Partial<Step>) => setSteps(steps.map((s, j) => (j === i ? { ...s, ...change } : s)));
  const handleCreate = async () => {
    setError(""); setMessage("");
    try {
      const res = await createCampaign({ name, subject_template: subject, body_template: body, sender_name: senderName, sender_email: senderEmail,
        sequence_steps: steps, send_window: window, timezone: zone, auto_send: autoSend });
      setCampaignId(res.data.id);
      setMessage("Campaign created.");
    } catch (err) { setError(errorMessage(err, "Could not create campaign")); }
  };
  const handleSend = async () => {
    setError(""); setMessage("");
    try { await triggerCampaign(campaignId); setMessage(autoSend ? "Campaign send started. Emails from a mailbox without a clean record yet wait in the review queue."
      : "Campaign started. Each email is written and waits in the review queue for your approval."); }
    catch (err) { setError(errorMessage(err, "Could not send campaign")); }
  };
  const toggleAutoSend = async (value: boolean) => {
    setAutoSend(value); if (!campaignId) return;
    try { await updateCampaign(campaignId, { auto_send: value }); setMessage(value ? "Auto-send on." : "Auto-send off: every email waits for review."); }
    catch (err) { setAutoSend(!value); setError(errorMessage(err, "Could not change auto-send")); }
  };
  const handleTest = async () => {
    setError(""); setMessage("");
    try { const res = await startAbTest(campaignId, { name: "Subject test", b: { subject: subjectB } }); setTest(res.data); setMessage("A/B test started."); }
    catch (err) { setError(errorMessage(err, "Could not start the test")); }
  };
  const refreshTest = async () => {
    try { const res = await getAbTest(campaignId); setTest(res.data); } catch (err) { setError(errorMessage(err, "Could not load the test")); }
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Campaigns</h1>
      <div className="bg-white p-6 rounded-lg shadow space-y-4">
        <input placeholder="Campaign Name" value={name} onChange={e => setName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Subject Template" value={subject} onChange={e => setSubject(e.target.value)} className="block w-full border p-2 rounded" />
        <textarea placeholder="Body Template. {{ evidence.text }} prints the lead's best researched fact." value={body} onChange={e => setBody(e.target.value)} className="block w-full border p-2 rounded" rows={4} />
        <input placeholder="Sender Name" value={senderName} onChange={e => setSenderName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Sender Email" value={senderEmail} onChange={e => setSenderEmail(e.target.value)} className="block w-full border p-2 rounded" />
        <div className="flex gap-4">
          <label className="flex-1 text-sm">Sending hours, Monday to Friday
            <input value={window} onChange={e => setWindow(e.target.value)} placeholder="9-17" className="block w-full border p-2 rounded" /></label>
          <label className="flex-1 text-sm">Timezone for leads without their own
            <input value={zone} onChange={e => setZone(e.target.value)} placeholder="Europe/London" className="block w-full border p-2 rounded" /></label>
        </div>
        <div className="space-y-3">
          <p className="font-semibold">Follow-ups</p>
          {steps.map((s, i) => (
            <div key={i} className="border rounded p-3 space-y-2">
              <div className="flex gap-2 items-center">
                <select value={s.type} onChange={e => setStep(i, { type: e.target.value })} className="border p-2 rounded">
                  {Object.entries(STEP_TYPES).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
                <label className="text-sm">after <input type="number" min={1} max={60} value={s.delay_days} onChange={e => setStep(i, { delay_days: Number(e.target.value) })} className="w-16 border p-1 rounded" /> days</label>
                <button onClick={() => setSteps(steps.filter((_, j) => j !== i))} className="ml-auto text-red-600 text-sm">Remove</button>
              </div>
              <textarea placeholder="Optional text. Empty: written for its job from your campaign text and the lead's facts." value={s.body_template} onChange={e => setStep(i, { body_template: e.target.value })} className="block w-full border p-2 rounded" rows={2} />
            </div>
          ))}
          <button onClick={() => setSteps([...steps, { type: steps.length ? "question" : "value", delay_days: 3, body_template: "" }])} className="border px-3 py-1 rounded text-sm">Add follow-up</button>
        </div>
        <label className="flex gap-2 items-start text-sm">
          <input type="checkbox" checked={autoSend} onChange={e => toggleAutoSend(e.target.checked)} className="mt-1" />
          <span>Auto-send once a mailbox has proven itself. Off: you approve every email in the review queue. On: emails from a mailbox with enough sends and a low bounce rate go out without review; the rest still wait for you.</span>
        </label>
        <button onClick={handleCreate} className="bg-blue-600 text-white px-4 py-2 rounded">Create Campaign</button>
        {campaignId && <button onClick={handleSend} className="bg-green-600 text-white px-4 py-2 rounded ml-4">Send Now</button>}
        {campaignId && (
          <div className="border-t pt-4 space-y-2">
            <p className="font-semibold">A/B test the subject</p>
            <p className="text-sm text-gray-600">Half of new leads get your subject, half get this one. A winner is named only when the reply rates differ beyond chance and each side has had enough sends.</p>
            <input placeholder="Subject B" value={subjectB} onChange={e => setSubjectB(e.target.value)} className="block w-full border p-2 rounded" />
            <button onClick={handleTest} className="border px-3 py-1 rounded">Start test</button>
            <button onClick={refreshTest} className="border px-3 py-1 rounded ml-2">Refresh results</button>
            {test && (
              <div className="text-sm">
                <p>Status: {test.status}{test.winner ? `, winner ${test.winner}` : ""}{test.p_value != null ? `, p = ${Number(test.p_value).toFixed(3)}` : ""}</p>
                {test.metrics && Object.entries(test.metrics).map(([v, m]: [string, any]) => <p key={v}>{v}: {m.replies} replies from {m.sent} sent</p>)}
              </div>
            )}
          </div>
        )}
        {message && <p className="text-green-600">{message}</p>}
        {error && <p className="text-red-600" role="alert">{error}</p>}
      </div>
    </div>
  );
}
