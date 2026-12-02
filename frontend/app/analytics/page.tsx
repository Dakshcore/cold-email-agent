"use client";
import { useEffect, useState } from "react";
import { getDashboard, getFunnel, errorMessage } from "@/lib/api";

export default function AnalyticsPage() {
  const [stats, setStats] = useState<any>(null);
  const [funnel, setFunnel] = useState<any>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    getDashboard().then(r => setStats(r.data)).catch(err => setError(errorMessage(err, "Could not load analytics")));
    getFunnel().then(r => setFunnel(r.data)).catch(err => setError(errorMessage(err, "Could not load funnel")));
  }, []);
  if (error && !stats) return <div className="text-red-600" role="alert">{error}</div>;
  if (!stats) return <div>Loading...</div>;
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Analytics</h1>
      {error && <p className="text-red-600 mb-4" role="alert">{error}</p>}
      <div className="grid grid-cols-4 gap-4 mb-8">
        {[{label:"Total Leads",value:stats.total_leads},{label:"Emails Sent",value:stats.total_sent},{label:"Open Rate",value:`${stats.open_rate}%`},{label:"Reply Rate",value:`${stats.reply_rate}%`},{label:"Click Rate",value:`${stats.click_rate}%`},{label:"Bounce Rate",value:`${stats.bounce_rate}%`},{label:"Meetings",value:stats.total_meetings},{label:"Replies",value:stats.total_replied}].map(s => (
          <div key={s.label} className="bg-white p-6 rounded-lg shadow"><p className="text-gray-500 text-sm">{s.label}</p><p className="text-3xl font-bold">{s.value}</p></div>
        ))}
      </div>
      {funnel && (
        <div className="bg-white p-6 rounded-lg shadow mb-8">
          <h2 className="text-xl font-bold mb-4">Conversion Funnel</h2>
          <div className="flex items-end gap-8 h-48">
            {(funnel.funnel || []).map((f: any) => {
              const maxCount = Math.max(0, ...(funnel.funnel || []).map((x: any) => x.count));
              return (
                <div key={f.stage} className="flex flex-col items-center flex-1">
                  <p className="font-bold mb-2">{f.count}</p>
                  <div className="w-full bg-blue-500 rounded-t" style={{ height: `${maxCount > 0 ? (f.count / maxCount) * 100 : 0}%` }} />
                  <p className="text-sm mt-2 text-gray-600">{f.stage}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
