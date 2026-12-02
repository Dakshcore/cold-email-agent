"use client";
import { useState } from "react";
import { uploadLeads } from "@/lib/api";

export default function LeadsPage() {
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState("");
  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; if (!file) return;
    setUploading(true);
    try { const res = await uploadLeads(file); setMessage(res.data.message); } catch { setMessage("Upload failed"); }
    setUploading(false);
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Leads</h1>
      <div className="bg-white p-6 rounded-lg shadow">
        <label className="block mb-4"><span className="text-gray-700">Upload CSV</span><input type="file" accept=".csv" onChange={handleUpload} className="mt-2 block" /></label>
        {uploading && <p>Uploading...</p>}
        {message && <p className="text-green-600">{message}</p>}
      </div>
    </div>
  );
}
