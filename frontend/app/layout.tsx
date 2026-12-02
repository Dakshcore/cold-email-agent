import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "Cold Email Agent", description: "AI-powered cold email automation" };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-gray-50 min-h-screen">
        <nav className="bg-white shadow-sm border-b">
          <div className="max-w-7xl mx-auto px-4 py-3 flex gap-6">
            <a href="/" className="font-bold text-lg">Cold Email Agent</a>
            <a href="/leads" className="text-gray-600 hover:text-black">Leads</a>
            <a href="/campaigns" className="text-gray-600 hover:text-black">Campaigns</a>
            <a href="/analytics" className="text-gray-600 hover:text-black">Analytics</a>
            <a href="/review" className="text-gray-600 hover:text-black">Review</a>
          </div>
        </nav>
        <main className="max-w-7xl mx-auto px-4 py-8">{children}</main>
      </body>
    </html>
  );
}
