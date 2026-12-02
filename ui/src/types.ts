import type { ActivityEvent } from './Activity';
import type { AvatarSettings } from './Avatar';
import type { ConversationSummary } from './ConversationHistory';
import type { AppPreferences } from './settings/preferences';
export type AgentSettings = {
  provider: string;
  model: string;
  model_path: string;
  base_url: string;
  api_key_env: string;
  system_prompt: string;
  ctx: number;
  max_tokens: number;
  temperature: number;
  max_iterations: number;
  max_tool_calls: number;
  turn_timeout_s: number;
  turn_token_budget: number;
  tools_enabled: boolean;
  read_only_tools?: boolean;
  context_protection: boolean;
  persist_sessions: boolean;
  helpers_enabled: boolean;
  helper_workers: number;
  helper_timeout_s: number;
  disabled_tools: string[];
};
export type Connection = {
  transport?: "streamable_http" | "stdio" | "discord" | "slack";
  preset?: string;
  command?: string;
  args?: string[];
  allowed_channels?: string[];
  name: string;
  url: string;
  token_env: string;
  enabled: boolean;
  allowed_tools: string[];
  timeout_s: number;
  connected?: boolean;
  error?: string;
};
export type Settings = {
  robot_name: string;
  robot_profile: string;
  app?: AppPreferences;
  agent: AgentSettings;
  voice: {
    enabled: boolean;
    speak_replies: boolean;
    microphone_enabled: boolean;
    voice: string;
    hearing: string;
    input_device: string | number | null;
    output_device: string | number | null;
  };
  avatar: AvatarSettings;
  appearance: {
    app_icon: string;
    menu_icon: string;
    menu_style: "classic" | "control_center";
  };
  integrations: Connection[];
};
export type State = {
  session?: string;
  ready: boolean;
  status: string;
  error?: string;
  model: string;
  provider: string;
  queued: number;
  voice: boolean;
  robot_name: string;
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    model_rounds?: number;
  };
};
export type Turn = {
  id: number;
  user: string;
  answer: string;
  outcome: string;
  error?: string;
};
export type Conversation = { state: State; history: Turn[]; activity: ActivityEvent[]; conversations: ConversationSummary[] };
export type Tool = {
  name: string;
  description: string;
  category: string;
  display_category?: string;
  permission: string;
  side_effect: string;
  available: boolean;
  enabled: boolean;
};
export type Skill = {
  name: string;
  description: string;
  category: string;
  origin: string;
  path: string;
};
export type Device = {
  hostname: string;
  platform: string;
  machine: string;
  cpu_percent?: number;
  ram_percent?: number;
  ram_total_gb?: number;
  disk_free_gb: number;
  state_dir: string;
  modules: { name: string; installed: boolean; version: string | null }[];
  capabilities: { name: string; status: string }[];
  audio_devices: {
    id: number;
    name: string;
    inputs: number;
    outputs: number;
  }[];
};
export type Model = { id: string; path?: string; source: string };
export type CatalogTool = { name: string; description: string; schema: unknown };
