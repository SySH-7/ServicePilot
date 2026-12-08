import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import { ApiError, request } from "../api";
import type { Session } from "./api";
import { Concepts, type Concept } from "./concepts";
import { Portal } from "./portal";
import { StaffSignIn } from "./signin";
import { Alert, Loading } from "./ui";
import { Workspace } from "./workspace";
import "./base.css";
import "./concepts.css";
import "./workspace.css";

const concept = new URLSearchParams(location.search).get("concept");
const prototype = concept === "graphite" || concept === "atelier" || concept === "mission" ? concept as Concept : null;
function App() {
  const [session, setSession] = useState<Session | null>();
  const [error, setError] = useState<unknown>(null);
  const [route, setRoute] = useState(() => location.hash.slice(1) || "tickets");
  useEffect(() => {
    const change = () => setRoute(location.hash.slice(1) || "tickets");
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    void request<Session>("/me").then(setSession).catch(problem => {
      if (problem instanceof ApiError && problem.status === 401) setSession(null);
      else setError(problem);
    });
  }, []);
  if (route === "portal") return <Portal />;
  if (error) return <Alert value={error} />;
  if (session === undefined) return <Loading />;
  if (!session) return <StaffSignIn onLogin={setSession} />;
  if (prototype) return <Concepts concept={prototype} session={session} />;
  return <Workspace route={route} session={session} onLogout={() => setSession(null)} />;
}

createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
