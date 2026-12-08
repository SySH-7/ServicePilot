import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import { ApiError, request, type Session } from "../api";
import { Concepts, type Concept } from "./concepts";
import { StaffSignIn } from "./signin";
import { Alert, Loading } from "./ui";
import "./base.css";
import "./concepts.css";

const concept = new URLSearchParams(location.search).get("concept");
function App() {
  const [session, setSession] = useState<Session | null>();
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    void request<Session>("/me").then(setSession).catch(problem => {
      if (problem instanceof ApiError && problem.status === 401) setSession(null);
      else setError(problem);
    });
  }, []);
  if (error) return <Alert value={error} />;
  if (session === undefined) return <Loading />;
  if (!session) return <StaffSignIn onLogin={setSession} />;
  return <Concepts concept={(["graphite", "atelier", "mission"].includes(concept ?? "") ? concept : "graphite") as Concept} session={session} />;
}

createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
