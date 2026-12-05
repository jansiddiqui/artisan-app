-- 002: record which LLM provider served each call (gemini | groq | fake).
-- Run once in Supabase -> SQL Editor. Safe to run again.

alter table public.llm_calls add column if not exists provider text;

-- Back-fill rows written before this column existed.
update public.llm_calls
set provider = case
    when model = 'fake' or model = 'none' then 'fake'
    when model like 'gemini%' then 'gemini'
    else 'unknown'
end
where provider is null;

create index if not exists llm_calls_provider_model_idx on public.llm_calls (provider, model);
