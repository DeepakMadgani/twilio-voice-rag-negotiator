export interface PolicyClause {
  clause_id: string;
  section: string;
  title: string;
  text: string;
  cited_count?: number;
  score?: number;
}

export interface TranscriptEvent {
  id: number;
  speaker: "rep" | "agent" | "rag" | "guard" | "operator" | "system";
  event_type: string;
  content: string;
  cited_sections: string[];
  created_at: string;
}

export interface SmsReceipt {
  id: number;
  case_id?: string;
  case_title?: string;
  provider?: string;
  settlement_status?: string;
  sid: string;
  recipient: string;
  status: string;
  body: string;
  mode: string;
  created_at: string;
}

export interface DisputeCase {
  case_id: string;
  title: string;
  provider: string;
  category: string;
  goal: string;
  target_amount: number;
  caller_phone: string;
  policy_title: string;
  status: string;
  call_sid: string;
  proposed_amount: number | null;
  proposed_summary: string;
  settlement_status: "none" | "pending" | "approved" | "rejected";
  steer_queue?: string[];
  created_at: string;
  clauses?: PolicyClause[];
  events?: TranscriptEvent[];
  sms_receipts?: SmsReceipt[];
}

export interface PresetScenario {
  id: string;
  title: string;
  provider: string;
  category: string;
  goal: string;
  target_amount: number;
  rep_sample_lines: string[];
  policy_title: string;
  policy_text: string;
}

export interface HealthStatus {
  ok: boolean;
  twilio_configured: boolean;
  public_tunnel_ready: boolean;
  llm_provider: string;
  public_base_url: string;
}
