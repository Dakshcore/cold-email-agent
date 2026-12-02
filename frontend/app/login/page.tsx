"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { login, register, errorMessage } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      if (mode === "signin") await login(email, password);
      else await register({ email, password, full_name: fullName, workspace_name: workspace });
      router.replace("/");
    } catch (err) {
      setError(errorMessage(err, mode === "signin" ? "Sign in failed" : "Could not create account"));
    }
    setBusy(false);
  };

  return (
    <div className="max-w-md mx-auto mt-12">
      <h1 className="text-3xl font-bold mb-6">{mode === "signin" ? "Sign in" : "Create account"}</h1>
      <form onSubmit={submit} className="bg-white p-6 rounded-lg shadow space-y-4">
        {mode === "signup" && (
          <>
            <input placeholder="Full Name" value={fullName} onChange={e => setFullName(e.target.value)} required className="block w-full border p-2 rounded" />
            <input placeholder="Workspace Name" value={workspace} onChange={e => setWorkspace(e.target.value)} required className="block w-full border p-2 rounded" />
          </>
        )}
        <input type="email" placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} required className="block w-full border p-2 rounded" />
        <input type="password" placeholder="Password" value={password} onChange={e => setPassword(e.target.value)} required className="block w-full border p-2 rounded" />
        {error && <p className="text-red-600" role="alert">{error}</p>}
        <button type="submit" disabled={busy} className="bg-blue-600 text-white px-4 py-2 rounded disabled:opacity-50">
          {busy ? "Please wait..." : mode === "signin" ? "Sign in" : "Create account"}
        </button>
        <p className="text-sm text-gray-600">
          {mode === "signin" ? "No account yet? " : "Already have an account? "}
          <button type="button" onClick={() => { setMode(mode === "signin" ? "signup" : "signin"); setError(""); }} className="text-blue-600 underline">
            {mode === "signin" ? "Create one" : "Sign in"}
          </button>
        </p>
      </form>
    </div>
  );
}
