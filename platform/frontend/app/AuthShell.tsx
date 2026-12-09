"use client";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getToken, logout } from "@/lib/api";

export default function AuthShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const isLogin = pathname === "/login";

  useEffect(() => {
    if (isLogin) { setReady(true); return; }
    if (!getToken()) { router.replace("/login"); return; }
    setReady(true);
  }, [isLogin, pathname, router]);

  if (isLogin) return <main className="max-w-7xl mx-auto px-4 py-8">{children}</main>;
  if (!ready) return <main className="max-w-7xl mx-auto px-4 py-8"><p className="text-gray-500">Loading...</p></main>;

  return (
    <>
      <nav className="bg-white shadow-sm border-b">
        <div className="max-w-7xl mx-auto px-4 py-3 flex gap-6 items-center">
          <a href="/" className="font-bold text-lg">Cold Email Agent</a>
          <a href="/leads" className="text-gray-600 hover:text-black">Leads</a>
          <a href="/campaigns" className="text-gray-600 hover:text-black">Campaigns</a>
          <a href="/analytics" className="text-gray-600 hover:text-black">Analytics</a>
          <a href="/review" className="text-gray-600 hover:text-black">Review</a>
          <a href="/deliverability" className="text-gray-600 hover:text-black">Deliverability</a>
          <a href="/compliance" className="text-gray-600 hover:text-black">Compliance</a>
          <button onClick={logout} className="ml-auto text-gray-600 hover:text-black">Sign out</button>
        </div>
      </nav>
      <main className="max-w-7xl mx-auto px-4 py-8">{children}</main>
    </>
  );
}
