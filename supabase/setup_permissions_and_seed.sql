-- Run this in your Supabase Dashboard -> SQL Editor.
-- It does NOT alter any table columns; it grants service_role access to the
-- existing tables (resolving HTTP 403 / 42501 permission denied) and seeds
-- default settings and follow-up templates.

GRANT USAGE ON SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO service_role;

-- 1. Seed default settings
INSERT INTO public.settings (key, value) VALUES
  ('company_name', '"Zodiac HR Consultants"'::jsonb),
  ('agent_name', '"Zodiac Voice Assistant"'::jsonb),
  ('max_concurrent_calls', '4'::jsonb),
  ('daily_call_cap', '100'::jsonb),
  ('followup_mode', '"approval"'::jsonb),
  ('calling_hours', '{"start":"09:30","end":"19:30","timezone":"Asia/Kolkata"}'::jsonb)
ON CONFLICT (key) DO NOTHING;

-- 2. Seed starter message templates
INSERT INTO public.message_templates (outcome, channel, subject, body, active) VALUES
  (
    'interested',
    'email',
    'Thank you for speaking with Zodiac HR Consultants',
    E'Hi {{name}},\n\nGreat speaking with you today regarding hiring support for {{company}}. As discussed, we would love to schedule a brief alignment call.\n\nWarm regards,\nZodiac HR Consultants',
    true
  ),
  (
    'interested',
    'whatsapp',
    NULL,
    'Hi {{name}}, thanks for speaking with Zodiac HR Consultants today! Happy to share candidate profiles for {{company}} whenever you are ready.',
    true
  ),
  (
    'callback_scheduled',
    'email',
    'Callback confirmed — Zodiac HR Consultants',
    E'Hi {{name}},\n\nThank you for your time today. We have noted your preferred callback time ({{callback_time}}) and will reconnect then.\n\nWarm regards,\nZodiac HR Consultants',
    true
  ),
  (
    'callback_scheduled',
    'whatsapp',
    NULL,
    'Hi {{name}}, confirming our callback from Zodiac HR Consultants around {{callback_time}}. Speak soon!',
    true
  ),
  (
    'not_connected',
    'whatsapp',
    NULL,
    'Hi {{name}}, we tried reaching you from Zodiac HR Consultants regarding {{company}}. Let us know a good time to connect.',
    true
  )
ON CONFLICT DO NOTHING;

-- 3. Provision your first Admin user:
-- Step A: Go to Supabase Dashboard -> Authentication -> Users -> "Add User" (Create user with email + password, Auto Confirm = ON).
-- Step B: Copy the created User UUID and run:
--
-- INSERT INTO public.app_users (id, full_name, role, active)
-- VALUES ('PASTE-AUTH-USER-UUID-HERE', 'Sanket Patil', 'admin', true)
-- ON CONFLICT (id) DO UPDATE SET role = 'admin', active = true;

