export type UserRole = 'admin' | 'employee';

export interface AppUser {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  active: boolean;
  created_at?: string;
}

export interface AppSettings {
  company_name: string;
  agent_name: string;
  sarvam_app_version?: number;
  max_concurrent_calls: number;
  daily_call_cap: number;
  followup_mode: 'auto' | 'approval';
  calling_hours: {
    start: string;
    end: string;
    timezone: string;
  };
}

export interface ParsedLeadRow {
  row_index: number;
  name: string;
  phone: string;
  raw_phone?: string;
  email: string;
  company: string;
  position: string;
  location: string;
  summary: string;
  extra: Record<string, unknown>;
  valid: boolean;
  is_duplicate: boolean;
  is_dnc: boolean;
  errors: string[];
  warnings: string[];
  skip: boolean;
}

export interface BatchRecord {
  id: string;
  name: string;
  status: string;
  total_leads: number;
  created_at: string;
  started_at?: string;
  finished_at?: string;
}

export interface LeadRecord {
  id: string;
  batch_id?: string;
  name?: string;
  phone: string;
  email?: string;
  company?: string;
  position?: string;
  location?: string;
  summary?: string;
  last_outcome?: string;
  do_not_call: boolean;
  created_at?: string;
}

export interface CallRecord {
  id: string;
  lead_id?: string;
  batch_id?: string;
  provider_call_id?: string;
  status: 'queued' | 'dialing' | 'in_progress' | 'completed' | 'failed';
  outcome?: string;
  outcome_note?: string;
  callback_at?: string;
  started_at?: string;
  ended_at?: string;
  duration_seconds?: number;
  transcript?: string;
  transcript_json?: Array<{ turn?: number; role: string; text: string }>;
  recording_path?: string;
  error?: string;
  created_at: string;
  lead?: LeadRecord;
  owner_id?: string;
  owner_name?: string;
  owner_role?: string;
}

export interface EmployeeActivitySummary {
  user_id: string;
  full_name: string;
  email: string;
  role: UserRole;
  active: boolean;
  batches_count: number;
  calls_total: number;
  connected: number;
  interested: number;
  callback_scheduled: number;
  not_interested: number;
  do_not_call: number;
  followups_sent: number;
  followups_pending: number;
  last_call_at?: string | null;
}

export interface FollowupRecord {
  id: string;
  call_id?: string;
  lead_id?: string;
  channel: 'email' | 'whatsapp';
  status: 'pending' | 'pending_approval' | 'sent' | 'failed' | 'cancelled';
  subject?: string;
  body: string;
  scheduled_for: string;
  sent_at?: string;
  attempts: number;
  error?: string;
  created_at: string;
  lead?: LeadRecord;
  owner_id?: string;
  owner_name?: string;
  owner_role?: string;
}

export interface EmployeeActivitySummary {
  user_id: string;
  full_name: string;
  email: string;
  role: UserRole;
  active: boolean;
  batches_count: number;
  calls_total: number;
  connected: number;
  interested: number;
  callback_scheduled: number;
  not_interested: number;
  do_not_call: number;
  followups_sent: number;
  followups_pending: number;
  last_call_at?: string | null;
}

export interface MessageTemplate {
  id: string;
  outcome: string;
  channel: 'email' | 'whatsapp';
  subject?: string;
  body: string;
  active: boolean;
}

