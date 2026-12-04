"use client";
import { useEffect, useState } from "react";
import { getPendingReviews, approveReview, rejectReview, errorMessage } from "@/lib/api";

export default function ReviewPage() {
  const [reviews, setReviews] = useState<any[]>([]);
  const [error, setError] = useState("");
  const fetchReviews = async () => {
    try { const res = await getPendingReviews(); setReviews(Array.isArray(res.data) ? res.data : []); setError(""); }
    catch (err) { setError(errorMessage(err, "Could not load review queue")); }
  };
  useEffect(() => { fetchReviews(); }, []);
  const act = async (fn: () => Promise<unknown>, fallback: string) => {
    try { await fn(); await fetchReviews(); } catch (err) { setError(errorMessage(err, fallback)); }
  };
  const approve = (id: string) => act(() => approveReview(id), "Could not approve email");
  const reject = (id: string) => act(() => rejectReview(id), "Could not reject email");
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Review Queue</h1>
      {error && <p className="text-red-600 mb-4" role="alert">{error}</p>}
      {!error && reviews.length === 0 && <p className="text-gray-500">No emails pending review.</p>}
      {reviews.map((r: any) => (
        <div key={r.id} className="bg-white p-6 rounded-lg shadow mb-4">
          <p className="text-sm text-gray-500 mb-2">To: {r.lead_id}{r.kind && r.kind !== "email" && <span className="ml-2 rounded bg-blue-100 px-2 py-0.5 text-blue-800">{r.kind === "booking" ? "Answer to a yes: calendar link" : "Answer to wrong person: referral ask"}</span>}</p>
          <p className="font-bold mb-2">{r.subject}</p>
          <p className="text-gray-700 mb-4">{r.body_text}</p>
          <div className="flex gap-4">
            <button onClick={() => approve(r.id)} className="bg-green-600 text-white px-4 py-2 rounded">Approve & Send</button>
            <button onClick={() => reject(r.id)} className="bg-red-600 text-white px-4 py-2 rounded">Reject</button>
          </div>
        </div>
      ))}
    </div>
  );
}
