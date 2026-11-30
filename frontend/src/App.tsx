import { useEffect, useState } from "react";
import { getHealth, type Health } from "./lib/api";
import "./App.css";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getHealth().then(setHealth).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="workspace">
      <header className="topbar">
        <span className="brand">R-Discovery Agent</span>
        <span className={"dot " + (health ? "ok" : error ? "err" : "wait")} />
        <span className="status">
          {health
            ? `service online · db ${health.db} · v${health.version}`
            : error
              ? "service offline"
              : "connecting…"}
        </span>
      </header>
      <main className="panels">
        <aside className="panel left">
          <h3>Projects</h3>
          <p className="muted">No projects yet.</p>
          <h3>Skills</h3>
          <p className="muted">Not loaded (M2).</p>
        </aside>
        <section className="panel center">
          <h3>Conversation</h3>
          <p className="muted">
            Conversational agent activates in M3. This is the M0 shell.
          </p>
        </section>
        <aside className="panel right">
          <h3>Task Context</h3>
          <p className="muted">State: —</p>
          <p className="muted">Data inspection: not run.</p>
        </aside>
      </main>
    </div>
  );
}
