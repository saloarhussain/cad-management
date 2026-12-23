-- ==============================================================================
-- Migration: Add API Automation System (API Keys, Webhooks & Request Logs)
-- Cadonce Python Dashboard (cadonce.com)
-- Enables automation via REST API v1, OpenAPI 3.1, Webhooks, and MCP Server
-- ==============================================================================

-- 1. API Keys Table (stores SHA-256 hash only; raw key is shown once on creation)
CREATE TABLE IF NOT EXISTS public.api_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    name text NOT NULL,
    key_prefix text NOT NULL,
    key_hash text NOT NULL UNIQUE,
    scopes text[] NOT NULL DEFAULT ARRAY[
        'summary:read',
        'projects:read',
        'projects:write',
        'clients:read',
        'clients:write',
        'designers:read',
        'invoices:read'
    ]::text[],
    is_active boolean NOT NULL DEFAULT true,
    request_count bigint NOT NULL DEFAULT 0,
    last_used_at timestamptz,
    expires_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON public.api_keys(user_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash ON public.api_keys(key_hash);

ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'api_keys' AND policyname = 'Users can manage their own api_keys'
    ) THEN
        CREATE POLICY "Users can manage their own api_keys"
        ON public.api_keys FOR ALL
        USING (auth.uid() = user_id)
        WITH CHECK (auth.uid() = user_id);
    END IF;
END $$;

-- 2. Webhook Subscriptions Table (for event-driven AI agent automations)
CREATE TABLE IF NOT EXISTS public.webhook_subscriptions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    name text NOT NULL,
    url text NOT NULL,
    secret text NOT NULL,
    events text[] NOT NULL DEFAULT ARRAY[
        'project.created',
        'project.updated',
        'project.status_changed',
        'project.deleted',
        'client.created',
        'designer.created'
    ]::text[],
    is_active boolean NOT NULL DEFAULT true,
    last_triggered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_webhook_subscriptions_user_id ON public.webhook_subscriptions(user_id);

ALTER TABLE public.webhook_subscriptions ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'webhook_subscriptions' AND policyname = 'Users can manage their own webhooks'
    ) THEN
        CREATE POLICY "Users can manage their own webhooks"
        ON public.webhook_subscriptions FOR ALL
        USING (auth.uid() = user_id)
        WITH CHECK (auth.uid() = user_id);
    END IF;
END $$;

-- 3. API Request Logs Table (telemetry & debugging for automations)
CREATE TABLE IF NOT EXISTS public.api_request_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    api_key_id uuid REFERENCES public.api_keys(id) ON DELETE SET NULL,
    method text NOT NULL,
    path text NOT NULL,
    status_code integer NOT NULL,
    ip_address text,
    user_agent text,
    duration_ms integer,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_api_request_logs_user_id_created ON public.api_request_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_api_request_logs_api_key_id ON public.api_request_logs(api_key_id);

ALTER TABLE public.api_request_logs ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'api_request_logs' AND policyname = 'Users can view their own api logs'
    ) THEN
        CREATE POLICY "Users can view their own api logs"
        ON public.api_request_logs FOR SELECT
        USING (auth.uid() = user_id);
    END IF;
END $$;

-- 4. Reload PostgREST schema cache
NOTIFY pgrst, 'reload schema';
