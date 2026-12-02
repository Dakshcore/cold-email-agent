"use client";
import { useEffect, useState } from "react";
import axios from "axios";

export default function ReviewPage() {
  const [reviews, setReviews] = useState<any[]>([]);
  const fetchReviews = async () => { const res = await axios.get("http://localhost:8000/api/review/pending"); setReviews(res.data); };
  useEffect(() => { fetchReviews(); }, []);
  const approve = async (id: string) => { await axios.post(`http://localhost:8000/api/review/${id}/approve`); fetchReviews(); };
  const reject = async (id: string) => { await axios.post(`http://localhost:8000/api/review/${id}/reject`); fetchReviews(); };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Review Queue</h1>
      {reviews.length === 0 && <p className="text-gray-500">No emails pending review.</p>}
      {reviews.map((r: any) => (
        <div key={r.id} className="bg-white p-6 rounded-lg shadow mb-4">
          <p className="text-sm text-gray-500 mb-2">To: {r.lead_id}</p>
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
