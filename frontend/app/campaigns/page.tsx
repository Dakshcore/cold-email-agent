"use client";
import { useState } from "react";
import { createCampaign, triggerCampaign } from "@/lib/api";

export default function CampaignsPage() {
  const [name, setName] = useState(""); const [subject, setSubject] = useState("");
  const [body, setBody] = useState(""); const [senderName, setSenderName] = useState("");
  const [senderEmail, setSenderEmail] = useState(""); const [campaignId, setCampaignId] = useState("");
  const handleCreate = async () => {
    const res = await createCampaign({ name, subject_template: subject, body_template: body, sender_name: senderName, sender_email: senderEmail, sequence_steps: [] });
    setCampaignId(res.data.id);
  };
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Campaigns</h1>
      <div className="bg-white p-6 rounded-lg shadow space-y-4">
        <input placeholder="Campaign Name" value={name} onChange={e => setName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Subject Template" value={subject} onChange={e => setSubject(e.target.value)} className="block w-full border p-2 rounded" />
        <textarea placeholder="Body Template" value={body} onChange={e => setBody(e.target.value)} className="block w-full border p-2 rounded" rows={4} />
        <input placeholder="Sender Name" value={senderName} onChange={e => setSenderName(e.target.value)} className="block w-full border p-2 rounded" />
        <input placeholder="Sender Email" value={senderEmail} onChange={e => setSenderEmail(e.target.value)} className="block w-full border p-2 rounded" />
        <button onClick={handleCreate} className="bg-blue-600 text-white px-4 py-2 rounded">Create Campaign</button>
        {campaignId && <button onClick={() => triggerCampaign(campaignId)} className="bg-green-600 text-white px-4 py-2 rounded ml-4">Send Now</button>}
      </div>
    </div>
  );
}
