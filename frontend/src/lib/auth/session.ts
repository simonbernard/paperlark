import { m } from "../../paraglide/messages";
import { request, send } from "../api";

/** A signed-in browser or sync client. */
export type Session = {
  id: string;
  label: string;
  kind: "browser" | "device";
  created_at: string;
  last_used_at: string | null;
  current: boolean;
};

/** Ends this browser's session; other devices stay signed in. */
export async function signOut(): Promise<void> {
  const sessions = await request<Session[]>("/api/auth/sessions");
  const current = sessions.find((session) => session.current);
  if (current) await send(`/api/auth/sessions/${current.id}`, "DELETE");
}

/** Names this browser in the list of signed-in devices, e.g. "Firefox on macOS". */
export function browserLabel(agent = navigator.userAgent): string {
  const browser = /Edg\//.test(agent) ? "Edge"
    : /Firefox\//.test(agent) ? "Firefox"
    : /Chrome\//.test(agent) ? "Chrome"
    : /Safari\//.test(agent) ? "Safari"
    : m.auth_browser();
  const system = /iPhone|iPad/.test(agent) ? "iOS"
    : /Android/.test(agent) ? "Android"
    : /Mac OS X/.test(agent) ? "macOS"
    : /Windows/.test(agent) ? "Windows"
    : /Linux/.test(agent) ? "Linux"
    : "";
  return system ? m.auth_browser_on_system({ browser, system }) : browser;
}
