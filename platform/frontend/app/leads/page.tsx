"use client";
import { useCallback, useEffect, useState } from "react";
import { uploadLeads, getLeads, errorMessage } from "@/lib/api";

export default function LeadsPage() {
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState<any[]>([]);
  const loadBlocked = useCallback(async () => {
    try { setBlocked((await getLeads()).data.filter((l: any) => l.send_block)); } catch (err) { setError(errorMessage(err, "Could not load leads")); }
  }, []);
  useEffect(() => { loadBlocked(); }, [loadBlocked]);
  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; if (!file) return;
    setUploading(true); setError(""); setMessage("");
    try { const res = await uploadLeads(file); setMessage(res.data.message); await loadBlocked(); } catch (err) { setError(errorMessage(err, "Upload failed")); }
    setUploading(false);
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Leads</h1>
      <div className="bg-white p-6 rounded-lg shadow mb-8">
        <label className="block mb-4"><span className="text-gray-700">Upload CSV</span><input type="file" accept=".csv" onChange={handleUpload} className="mt-2 block" /></label>
        <p className="text-gray-600 text-sm mb-4">
          Needs an <code>email</code> column. Optional columns decide which country rules apply: <code>country</code> (two letters),{" "}
          <code>subscriber_type</code> (corporate or individual), <code>address_source</code> (where the address is published),{" "}
          <code>consent_at</code> and <code>consent_source</code> (both, or consent is not recorded).
        </p>
        {uploading && <p>Uploading...</p>}
        {message && <p className="text-green-600">{message}</p>}
        {error && <p className="text-red-600" role="alert">{error}</p>}
      </div>
      {blocked.length > 0 && (
        <div className="bg-white p-6 rounded-lg shadow">
          <h2 className="text-xl font-bold mb-1">Cannot be emailed yet ({blocked.length})</h2>
          <p className="text-gray-600 mb-4">Their country&apos;s rules refuse a first email. Record the missing facts with <code>PATCH /api/leads/&#123;id&#125;/compliance</code>, or change the settings and run the recheck on the Compliance page.</p>
          <table className="w-full text-sm">
            <thead><tr className="text-left border-b"><th className="py-2">Email</th><th>Country</th><th>Why</th></tr></thead>
            <tbody>
              {blocked.map((l) => (
                <tr key={l.id} className="border-b align-top">
                  <td className="py-2 pr-2">{l.email}</td><td className="pr-2">{l.country || "unknown"}</td><td>{l.send_block}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
