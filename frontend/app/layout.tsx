import type { Metadata } from "next";
import "./globals.css";
import AuthShell from "./AuthShell";
export const metadata: Metadata = { title: "Cold Email Agent", description: "AI-powered cold email automation" };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-gray-50 min-h-screen">
        <AuthShell>{children}</AuthShell>
      </body>
    </html>
  );
}
