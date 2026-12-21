/**
 * mastra-posthog — trace validation.
 *
 * Confirms that the trace one agent run emitted has landed in PostHog:
 *
 *   1) run your agent once and print getTraceId(result), then
 *   2) MASTRAHOG_TRACE_ID=<that id> \
 *      POSTHOG_PERSONAL_API_KEY=phx_… POSTHOG_PROJECT_ID=12345 \
 *        npx tsx@4.23.15 validate-trace.ts
 *
 * It reads back from PostHog (needs a personal API key, phx_…, + project id —
 * these are READ creds, distinct from the phc_ project token used to send).
 * No dependencies — uses global fetch (Node 18+).
 *
 * Exit code 0 = the trace has at least one $ai_generation event (PASS),
 * 1 = it has none / misconfigured (FAIL).
 */
const PROJECT_ID = process.env.POSTHOG_PROJECT_ID;
const PERSONAL_KEY = process.env.POSTHOG_PERSONAL_API_KEY;
const TRACE_ID = process.env.MASTRAHOG_TRACE_ID;
const INGEST_HOST = process.env.POSTHOG_HOST ?? 'https://us.i.posthog.com';
const WINDOW_MINUTES = Number(process.env.MASTRAHOG_WINDOW_MINUTES ?? 30);

/** The query API lives on the app host (no `.i.`), e.g. eu.i.posthog.com → eu.posthog.com. */
function apiHost(ingest: string): string {
  if (process.env.POSTHOG_API_HOST) return process.env.POSTHOG_API_HOST;
  return ingest.replace('://eu.i.', '://eu.').replace('://us.i.', '://us.').replace('://app.i.', '://app.');
}

async function main(): Promise<void> {
  if (!PROJECT_ID || !PERSONAL_KEY) {
    console.error(
      'aitrace: set POSTHOG_PROJECT_ID and POSTHOG_PERSONAL_API_KEY (phx_…) to validate ingestion.\n' +
        'These are read-only credentials, separate from the phc_ project token used to send traces.',
    );
    process.exit(1);
  }
  if (!PERSONAL_KEY.startsWith('phx_')) {
    console.error('aitrace: POSTHOG_PERSONAL_API_KEY should be a personal API key (phx_…).');
    process.exit(1);
  }
  // Mastra trace ids are 1-32 hex characters.
  if (!TRACE_ID || !/^[0-9a-f]{1,32}$/i.test(TRACE_ID)) {
    console.error(
      'aitrace: set MASTRAHOG_TRACE_ID to the id getTraceId(result) returned for the run you are validating ' +
        '(1-32 hex characters).\n' +
        'If it returned undefined, that run was not traced: check the observability wiring and sampleRate.',
    );
    process.exit(1);
  }

  const url = `${apiHost(INGEST_HOST)}/api/projects/${PROJECT_ID}/query/`;
  const query = {
    kind: 'HogQLQuery',
    query:
      "SELECT properties.$ai_model AS model, count() AS generations, " +
      "countIf(properties.$ai_is_error = true) AS errors, max(timestamp) AS latest " +
      "FROM events WHERE event = '$ai_generation' AND properties.$ai_trace_id = {trace_id} " +
      `AND timestamp > now() - INTERVAL ${WINDOW_MINUTES} MINUTE ` +
      'GROUP BY model ORDER BY generations DESC',
    // PostHog binds {trace_id} as a constant, so the id is never parsed as HogQL.
    values: { trace_id: TRACE_ID },
  };

  const res = await fetch(url, {
    method: 'POST',
    headers: { Authorization: `Bearer ${PERSONAL_KEY}`, 'Content-Type': 'application/json' },
    // force_blocking: PostHog caches query results by query text — a validator
    // must always recompute, or a stale empty cache yields false negatives.
    body: JSON.stringify({ query, refresh: 'force_blocking' }),
  });

  if (!res.ok) {
    console.error(`aitrace: PostHog query failed (HTTP ${res.status}). Check project id + personal key + host.`);
    console.error((await res.text()).slice(0, 400));
    process.exit(1);
  }

  const data = (await res.json()) as { results?: Array<[string, number, number, string]> };
  const rows = data.results ?? [];

  if (rows.length === 0) {
    console.error(
      `aitrace: FAIL — no $ai_generation events for trace ${TRACE_ID} in the last ${WINDOW_MINUTES}m.\n` +
        'Did that run call a model, and flush before it exited (await mastra.shutdown())?\n' +
        'Is POSTHOG_HOST the region your project lives in (eu vs us)?\n' +
        'Ingestion can take about a minute after the run.',
    );
    process.exit(1);
  }

  const totalGens = rows.reduce((s, r) => s + Number(r[1]), 0);
  const totalErrs = rows.reduce((s, r) => s + Number(r[2]), 0);
  console.log(`aitrace: PASS — trace ${TRACE_ID} reached PostHog with ${totalGens} generation(s).`);
  for (const [model, gens, errs, latest] of rows) {
    console.log(`  • ${model}: ${gens} generation(s), ${errs} error(s), latest ${latest}`);
  }
  console.log(`Errors flagged on its generations: ${totalErrs}. View: AI engineering → Traces / Errors.`);
}

main().catch((err) => {
  console.error('aitrace: validation crashed:', err instanceof Error ? err.message : String(err));
  process.exit(1);
});
