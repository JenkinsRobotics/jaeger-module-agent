import type { AgentSettings, Tool } from "./App";

export type Access = "chat" | "read" | "full" | "custom";

/** Unknown or unclassified tools never count as read-only. Both composer and menu use this rule. */
export function accessLevel(settings: Pick<AgentSettings, "tools_enabled" | "disabled_tools">, tools: Tool[]): Access {
  if (!settings.tools_enabled) return "chat";
  if (!settings.disabled_tools.length) return "full";
  const off = new Set(settings.disabled_tools);
  const notRead = tools.filter(t => t.side_effect !== "read");
  return tools.length && off.size === notRead.length && notRead.every(t => off.has(t.name)) ? "read" : "custom";
}
