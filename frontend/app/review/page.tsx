"use client";
import { useEffect, useState } from "react";
import { getPendingReviews, approveReview, rejectReview, editReview, errorMessage } from "@/lib/api";

const stepLabel = (r: any) => r.kind === "booking" ? "Answer to a yes: calendar link" : r.kind === "referral" ? "Answer to wrong person: referral ask"
  : r.step === 0 ? "First email" : r.step ? `Follow-up ${r.step}` : "Email";

export default function ReviewPage() {
  const [reviews, setReviews] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ subject: "", body: "" });
  const fetchReviews = async () => {
    try { const res = await getPendingReviews(); setReviews(Array.isArray(res.data) ? res.data : []); setError(""); }
    catch (err) { setError(errorMessage(err, "Could not load review queue")); }
  };
  useEffect(() => { fetchReviews(); }, []);
  const act = async (fn: () => Promise<any>, fallback: string) => {
    try {
      const res = await fn(); setEditing(null);
      setNotice(res?.data?.status === "approved" ? "Approved. It goes out at the next sequence run, inside the lead's hours." : res?.data?.status === "sent" ? "Sent." : "");
      await fetchReviews();
    } catch (err) { setError(errorMessage(err, fallback)); }
  };
  const startEdit = (r: any) => { setEditing(r.id); setDraft({ subject: r.subject, body: r.body_html || r.body_text }); };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-2">Review Queue</h1>
      <p className="text-gray-600 mb-6">Campaign emails wait here until you approve them. A campaign with auto-send on skips this step only once its mailbox has a clean record.</p>
      {error && <p className="text-red-600 mb-4" role="alert">{error}</p>}
      {notice && <p className="text-green-700 mb-4" role="status">{notice}</p>}
      {!error && reviews.length === 0 && <p className="text-gray-500">No emails pending review.</p>}
      {reviews.map((r: any) => (
        <div key={r.id} className="bg-white p-6 rounded-lg shadow mb-4">
          <p className="text-sm text-gray-500 mb-1">To: <span className="font-medium text-gray-800">{r.lead_email || r.lead_id}</span>
            <span className="ml-2 rounded bg-blue-100 px-2 py-0.5 text-blue-800">{stepLabel(r)}</span></p>
          {r.sender && <p className="text-sm text-gray-500 mb-1">From: {r.sender}</p>}
          {r.held_because && <p className="text-xs text-gray-500 mb-3">Held because {r.held_because}</p>}
          {editing === r.id ? (
            <div className="mb-4 space-y-2">
              <input aria-label="Subject" className="w-full border rounded px-3 py-2" value={draft.subject} onChange={e => setDraft({ ...draft, subject: e.target.value })} />
              <textarea aria-label="Body (HTML)" className="w-full border rounded px-3 py-2 h-48 font-mono text-sm" value={draft.body} onChange={e => setDraft({ ...draft, body: e.target.value })} />
            </div>
          ) : (<>
            <p className="font-bold mb-2">{r.subject}</p>
            <p className="text-gray-700 mb-4 whitespace-pre-wrap">{r.body_text}</p>
          </>)}
          <div className="flex gap-4">
            {editing === r.id ? (<>
              <button onClick={() => act(() => editReview(r.id, draft.subject, draft.body), "Could not save and approve")} className="bg-green-600 text-white px-4 py-2 rounded">Save & Approve</button>
              <button onClick={() => setEditing(null)} className="border px-4 py-2 rounded">Cancel</button>
            </>) : (<>
              <button onClick={() => act(() => approveReview(r.id), "Could not approve email")} className="bg-green-600 text-white px-4 py-2 rounded">Approve</button>
              <button onClick={() => startEdit(r)} className="border px-4 py-2 rounded">Edit</button>
              <button onClick={() => act(() => rejectReview(r.id), "Could not reject email")} className="bg-red-600 text-white px-4 py-2 rounded">Reject</button>
            </>)}
          </div>
        </div>
      ))}
    </div>
  );
}
