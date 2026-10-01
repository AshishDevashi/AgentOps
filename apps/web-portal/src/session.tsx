import { createContext, useContext } from "react";
import type { Schema } from "./api";

export type Team = { id: string; name: string; roles: string[] };
export type Session = { user: Schema["CurrentUser"]; team: Team };
export const SessionContext = createContext<Session | null>(null);

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("Select a team to continue.");
  return session;
}

export function can(team: Team, ...roles: string[]) {
  return team.roles.some((role) => roles.includes(role));
}
