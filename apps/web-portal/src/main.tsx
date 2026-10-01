import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import {
  Activity,
  Boxes,
  ChevronDown,
  Cpu,
  LayoutDashboard,
  LogOut,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Link,
  NavLink,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";
import { ApiError, api, loaded, writeHeaders } from "./api";
import type { Schema } from "./api";
import { Busy, Empty, Failure, Heading } from "./components";
import { AgentDetail, Agents, NewAgent, Tools } from "./registry";
import { Overview } from "./overview";
import { can, SessionContext } from "./session";
import type { Team } from "./session";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 1500 } },
});

function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <ShieldCheck size={21} />
      </span>
      <span>AgentOps</span>
    </div>
  );
}

function Login() {
  return (
    <main className="login">
      <section className="login-panel">
        <Brand />
        <h1>Sign in to AgentOps</h1>
        <p>Access your team’s agent registry and execution controls.</p>
        <a className="button button-primary" href="/api/v1/auth/login">
          Sign in with Keycloak
        </a>
      </section>
    </main>
  );
}

function Shell({ user }: { user: Schema["CurrentUser"] }) {
  const navigate = useNavigate();
  const [selected, choose] = useState("");
  const [logoutError, report] = useState<Error>();
  const groups = new Map<string, Team>();
  for (const membership of user.memberships) {
    const team = groups.get(membership.team_id) ?? {
      id: membership.team_id,
      name: membership.team_name,
      roles: [],
    };
    team.roles.push(membership.role);
    groups.set(team.id, team);
  }
  const teams = [...groups.values()].sort((a, b) =>
    a.name.localeCompare(b.name),
  );
  const active = groups.get(selected) ?? teams[0];

  async function logout() {
    const response = await fetch("/api/v1/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: writeHeaders(user.csrf_token),
    });
    if (response.ok) {
      queryClient.clear();
      location.assign("/");
    } else
      report(new ApiError(response.status, "Sign-out could not be completed."));
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <Link className="brand-link" to="/">
          <Brand />
        </Link>
        <nav aria-label="Main navigation" className="menu">
          {active && can(active, "viewer", "operator", "admin") && (
            <NavLink end to="/">
              <LayoutDashboard size={18} />
              Overview
            </NavLink>
          )}
          {active && can(active, "viewer", "developer", "admin") && (
            <NavLink to="/agents">
              <Cpu size={18} />
              Agents
            </NavLink>
          )}
          {active && can(active, "viewer", "admin") && (
            <NavLink to="/tools">
              <Boxes size={18} />
              Tools
            </NavLink>
          )}
        </nav>
      </aside>
      <div className="workbench">
        <header className="topbar">
          {active ? (
            <label className="team-select">
              <span>Team</span>
              <span className="select-wrap">
                <select
                  aria-label="Team"
                  value={active.id}
                  onChange={(e) => {
                    choose(e.target.value);
                    navigate("/");
                  }}
                >
                  {teams.map((team) => (
                    <option key={team.id} value={team.id}>
                      {team.name}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} aria-hidden="true" />
              </span>
            </label>
          ) : (
            <span>Workspace</span>
          )}
          <div className="identity">
            <span>{user.user.display_name}</span>
            <button
              title="Sign out"
              aria-label="Sign out"
              className="button button-subtle"
              onClick={() => {
                void logout().catch(report);
              }}
            >
              <LogOut size={17} />
            </button>
          </div>
        </header>
        <main id="content" className="content">
          {logoutError && <Failure error={logoutError} />}
          {active ? (
            <SessionContext.Provider value={{ user, team: active }}>
              <Routes>
                <Route
                  index
                  element={
                    can(active, "viewer", "operator", "admin") ? (
                      <Overview key={active.id} />
                    ) : (
                      <Empty>
                        Your role does not grant access to the overview.
                      </Empty>
                    )
                  }
                />
                <Route path="agents" element={<Agents key={active.id} />} />
                <Route path="agents/new" element={<NewAgent />} />
                <Route path="agents/:id" element={<AgentDetail />} />
                <Route path="tools" element={<Tools key={active.id} />} />
                <Route
                  path="*"
                  element={
                    <>
                      <Heading title="Page unavailable" />
                      <Empty>
                        Use the navigation to return to your workspace.
                      </Empty>
                    </>
                  }
                />
              </Routes>
            </SessionContext.Provider>
          ) : (
            <Empty>Your account has no active team memberships.</Empty>
          )}
        </main>
      </div>
    </div>
  );
}

function App() {
  const session = useQuery({
    queryKey: ["session"],
    queryFn: async () => loaded(await api.GET("/api/v1/me")),
  });
  if (session.isPending)
    return (
      <main className="standalone">
        <Activity />
        <Busy />
      </main>
    );
  if (session.error instanceof ApiError && session.error.status === 401)
    return <Login />;
  if (session.error)
    return (
      <main className="standalone">
        <Failure error={session.error} />
      </main>
    );
  return <Shell user={session.data} />;
}

const root = document.getElementById("root");
if (root)
  createRoot(root).render(
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>,
  );
