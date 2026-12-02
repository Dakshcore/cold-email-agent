export default function Dashboard() {
  return (
    <div>
      <h1 className="text-3xl font-bold mb-6">Dashboard</h1>
      <div className="grid grid-cols-4 gap-4">
        {["Total Leads","Emails Sent","Open Rate","Replies"].map(label => (
          <div key={label} className="bg-white p-6 rounded-lg shadow">
            <p className="text-gray-500 text-sm">{label}</p>
            <p className="text-3xl font-bold">0</p>
          </div>
        ))}
      </div>
    </div>
  );
}
