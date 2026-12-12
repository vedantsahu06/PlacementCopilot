import { Loader2, LogIn, Route, UserPlus } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Field, TextInput } from "@/components/form-controls";
import { Button } from "@/components/ui/button";
import { AuthRequestError, login, register } from "@/lib/auth";
import { cn } from "@/lib/utils";

type Mode = "login" | "register";

export function AuthView({ notice }: { notice?: string }) {
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (mode === "register" && password.length < 8) {
      setError("Use at least 8 characters for the password.");
      return;
    }
    setPending(true);
    try {
      if (mode === "login") {
        await login(email.trim(), password);
      } else {
        await register(email.trim(), password, name.trim() || undefined);
      }
    } catch (err) {
      setError(
        err instanceof AuthRequestError
          ? err.message
          : "Could not reach the server. Check your connection and try again.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-3">
          <span className="grid size-9 place-items-center rounded-lg border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
            <Route className="size-4" />
          </span>
          <div>
            <p className="text-sm font-semibold tracking-tight">Placement Copilot</p>
            <p className="text-xs text-zinc-500">Resume, jobs, roadmap, and interview prep</p>
          </div>
        </div>

        <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg border border-white/[0.06] bg-white/[0.02] p-1">
          {(["login", "register"] as const).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => {
                setMode(value);
                setError(null);
              }}
              aria-pressed={mode === value}
              className={cn(
                "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                mode === value
                  ? "bg-emerald-400/10 text-emerald-200"
                  : "text-zinc-500 hover:text-zinc-200",
              )}
            >
              {value === "login" ? "Sign in" : "Create account"}
            </button>
          ))}
        </div>

        {notice ? (
          <p className="mb-4 rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-xs text-amber-200">
            {notice}
          </p>
        ) : null}

        <form onSubmit={submit} className="space-y-4" noValidate>
          {mode === "register" ? (
            <Field label="Name (optional)">
              <TextInput
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="name"
                maxLength={120}
              />
            </Field>
          ) : null}
          <Field label="Email">
            <TextInput
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              maxLength={254}
            />
          </Field>
          <Field
            label="Password"
            hint={mode === "register" ? "At least 8 characters." : undefined}
          >
            <TextInput
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              maxLength={128}
            />
          </Field>

          {error ? (
            <p role="alert" className="text-xs text-red-300">
              {error}
            </p>
          ) : null}

          <Button type="submit" className="w-full" disabled={pending || !email || !password}>
            {pending ? (
              <Loader2 className="animate-spin" />
            ) : mode === "login" ? (
              <LogIn />
            ) : (
              <UserPlus />
            )}
            {mode === "login" ? "Sign in" : "Create account"}
          </Button>
        </form>

        <p className="mt-6 text-[11px] leading-5 text-zinc-600">
          Your resumes, reports, and plans are private to your account. Nothing is shared with
          other users.
        </p>
      </div>
    </div>
  );
}

export function SessionSplash() {
  return (
    <div className="grid min-h-screen place-items-center text-zinc-500">
      <Loader2 className="size-5 animate-spin" aria-label="Restoring your session" />
    </div>
  );
}
