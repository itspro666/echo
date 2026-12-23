export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface User {
  id: string;
  name: string;
  email: string;
  email_verified: boolean;
  account_status: string;
  subscription_plan: string;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
}

export interface Memory {
  id: string;
  content: string;
  summary: string | null;
  memory_type: string;
  state: string;
  importance_score: number;
  confidence_score: number;
  verification_status: string;
  tags: string[];
  created_at: string;
  updated_at: string;
  // Returned by `MemoryOut`; optional because older payloads and tests omit them.
  source_message_id?: string | null;
  source_conversation_id?: string | null;
  superseded_by_memory_id?: string | null;
  last_accessed_at?: string | null;
}

/** One immutable row of `memory_versions`, as returned by the history endpoint. */
export interface MemoryVersion {
  id: string;
  version: number;
  content: string;
  change_reason: string;
  changed_by: string;
  source_message_id: string | null;
  source_conversation_id: string | null;
  related_memory_id: string | null;
  created_at: string;
}

export interface Goal {
  id: string;
  title: string;
  description: string | null;
  status: string;
  priority: number;
  target_date: string | null;
  progress_percentage: number;
  created_at: string;
  milestones: Milestone[];
}

export interface Milestone {
  id: string;
  title: string;
  status: string;
  position: number;
}

export interface MoodEntry {
  id: string;
  mood_score: number;
  emotion_label: string | null;
  user_note: string | null;
  created_at: string;
}

export interface ChatResponse {
  conversation_id: string;
  message_id: string;
  reply: string;
  memory_references: { id: string; content: string; memory_type: string; confidence: number }[];
  usage: Record<string, unknown>;
}
