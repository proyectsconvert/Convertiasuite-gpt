ALTER TABLE public.api_keys
    ADD COLUMN IF NOT EXISTS tenant_id uuid,
    ADD COLUMN IF NOT EXISTS allowed_campaign_ids uuid[];

UPDATE public.api_keys
SET tenant_id = COALESCE(tenant_id, gen_random_uuid()),
    allowed_campaign_ids = COALESCE(allowed_campaign_ids, '{}'::uuid[]);

ALTER TABLE public.api_keys
    ALTER COLUMN tenant_id SET DEFAULT gen_random_uuid(),
    ALTER COLUMN tenant_id SET NOT NULL,
    ALTER COLUMN allowed_campaign_ids SET DEFAULT '{}'::uuid[],
    ALTER COLUMN allowed_campaign_ids SET NOT NULL;

COMMENT ON COLUMN public.api_keys.tenant_id IS
    'Trusted tenant namespace for external API key requests; never supplied by callers.';

COMMENT ON COLUMN public.api_keys.allowed_campaign_ids IS
    'Campaign grants for this key. Existing keys default to no campaign access and require explicit admin assignment.';
