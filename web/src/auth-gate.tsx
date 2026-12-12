import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import App from "./App";
import { AuthView, SessionSplash } from "./components/auth-view";
import { refreshSession, useSession } from "./lib/auth";

/** Every screen needs a signed-in user; the gate restores the session on load. */
export function AuthGate() {
  const session = useSession();
  const queryClient = useQueryClient();

  useEffect(() => {
    void refreshSession();
  }, []);

  useEffect(() => {
    // Never show one user's cached data to the next user on this browser.
    if (session.status === "signed_out") queryClient.clear();
  }, [session.status, queryClient]);

  if (session.status === "loading") return <SessionSplash />;
  if (session.status === "signed_out") return <AuthView notice={session.reason} />;
  return <App key={session.user.user_id} user={session.user} />;
}
