"use client";
import { useEffect, useState } from "react";
import { getDashboard, errorMessage } from "@/lib/api";

const num = (v: any) => (typeof v === "number" ? v : Number(v) || 0);
const pct = (rate: any, count: any, total: any) => {
  if (typeof rate === "number") return `${Math.round(rate * 10) / 10}%`;
  const t = num(total);
  return t > 0 ? `${Math.round((num(count) / t) * 1000) / 10}%` : "0%";
};

export default function Dashboard() {
  const [stats, setStats] = useState<any>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getDashboard()
      .then(r => setStats(r.data))
      .catch(err => setError(errorMessage(err, "Could not load dashboard")))
      .finally(() => setLoading(false));
  }, []);

  const cards = stats ? [
    { label: "Total Leads", value: num(stats.total_leads) },
    { label: "Emails Sent", value: num(stats.total_sent) },
    { label: "Open Rate", value: pct(stats.open_rate, stats.total_opened, stats.total_sent) },
    { label: "Replies", value: num(stats.total_replied) },
  ] : [];

  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Dashboard</h1>
      {loading && <p className="text-gray-500">Loading...</p>}
      {error && <p className="text-red-600" role="alert">{error}</p>}
      <div className="grid grid-cols-4 gap-4">
        {cards.map(c => (
          <div key={c.label} className="bg-white p-6 rounded-lg shadow">
            <p className="text-gray-500 text-sm">{c.label}</p>
            <p className="text-3xl font-bold">{c.value}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
