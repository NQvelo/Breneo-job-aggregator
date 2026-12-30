# Railway: Daily cron for job data updates (`fetch_jobs`)

The daily cron refreshes the four Georgian boards and the international feeds in
[the source policy](docs/worldwide-remote-sources-ka.md). The public feeds use no paid API keys.
Employer postings remain under the employer's control.
There is no HTTP trigger endpoint; the cron service runs the management command directly.

---

## 1. Web service (no change)

There is no `railway.toml`; all Railway settings are managed in the dashboard.
The web service uses the `Procfile` unless a Custom Start Command is set in its settings.
Do **not** use the cron command as the web service start command.

---

## 2. Cron service for `fetch_jobs`

1. In the Railway project, click **New** → **Empty Service** (or duplicate the web service).
2. Connect it to the **same GitHub repo** (Breneo-job-aggregator), same branch.
3. **Settings** for this service:
   - **Config-as-code path:** leave empty.
   - **Custom Start Command** (required — without it the `Procfile` starts Gunicorn and the run never exits):
     ```bash
     python manage.py migrate --noinput && python manage.py fetch_jobs && python manage.py enrich_jobs_ai && python manage.py refresh_job_matches
     ```
   - **Cron Schedule:** `45 20 * * *` — every day at 20:45 UTC = **00:45 Georgia time (UTC+4)**.
   - **Restart Policy:** `Never` (a cron run must exit; it must not be restarted in a loop).
4. **Variables:** reference the same variables as the web service — at minimum `DATABASE_URL`
   (link the Postgres service), `GROQ_API_KEY` and `GEMINI_API_KEY` for AI summaries. Without either
   key `enrich_jobs_ai` skips and jobs keep the rule-based fields. Optional:
   - `GROQ_ENRICHMENT_MODELS` — comma-separated Groq models to rotate
     (default `openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b`), `GROQ_ENRICHMENT_TPM` (default 8000).
   - `GEMINI_MODEL` / `GEMINI_ENRICHMENT_MODEL` (default `gemini-2.5-flash`).
   - `AI_MAX_INPUT_TOKENS` (posting text per job, default 1500), `AI_ENRICH_MAX_PER_RUN` (default 1500),
     `AI_ENRICH_WORKERS` (default 3 parallel requests).
   - `AI_JOBS_PER_DAY` (default 200): how many jobs the AI can summarize a day; caps new jobs per run.
   - `AI_ONLY_LISTINGS` (default 1; set it on the web service): `0` also lists jobs without an AI summary.
5. Deploy. Then open the service → **Deployments** and check the logs of the next run.

If a run is still active when the next one is due, Railway skips the new run.

---

## 3. What a run does

0. Re-checks every stored, active international job against the location and role rules below and
   hides the ones that fail (also available on its own: `python manage.py prune_international_jobs`).
1. Fetches every source in `COMPANIES` (`jobs/management/commands/fetch_jobs.py`), adding at most
   `AI_JOBS_PER_DAY` minus the jobs still waiting for an AI summary as **new** jobs, so the AI step can
   summarize every one of them (no AI key → no new jobs). International sources go first but take at
   most `AI_INTERNATIONAL_SHARE` percent (default 50); the Georgian boards split what is left, and jobs.ge / hr.ge only open that many detail pages. New jobs over the
   limit are left for later runs. Stored jobs are always refreshed. `--no-ai-limit` adds everything.
   `python manage.py trim_ai_backlog [--delete]` deletes waiting jobs beyond the newest `AI_JOBS_PER_DAY`.
   - Use `--add-only` for a supplemental import that leaves all existing job rows untouched.
   - **Tech roles only** across all sources. The title and, for ambiguous roles, the description
     must establish technical work. Employer sector does not determine eligibility. A bank developer
     qualifies and a bank cashier does not. Migration 0051 marks existing rows without deleting
     jobs or their applications. Edits to the title or description recompute eligibility. The public
     catalog, matching, search and enrichment queue all use this flag.
   - **Georgian boards** (jobs.ge, hr.ge, myjobs.ge, jobs.ss.ge) use selected categories including
     IT, design and banking (see `jobs/fetchers.py`). Onsite jobs in Georgia
     are kept. An ad cross-posted on several boards is kept once, preferring jobs.ge.
   - jobs.ss.ge reads the public vacancy list without a homepage session. If the provider
     restricts access from your hosting network, request provider approval for the scheduled
     worker or configure a provider-issued search API bearer token as `JOBS_SS_GE_API_TOKEN`
     on the fetching service. Store only the token value in Railway secrets. With this setting
     the worker contacts only the search API. A denied or incomplete fetch stops that source
     and preserves its stored rows during cleanup. Deadlines still apply.
   - jobs.ge follows an English-only posting when the Georgian page links to the same job ID
     on jobs.ge. Both pages count toward the detail request limit.
   - **International imports** require an explicit worldwide remote location or hiring statement,
     an eligible role, no conflicting restrictions and a public application form. Generic remote jobs
     and international postings restricted to Georgia are excluded. The region override was removed.
     Use `python manage.py fetch_jobs --international-only --no-ai-limit` for an international-only run.
     This skips Georgian fetching and cleanup. It does not change the visibility setting for AI summaries.
   - Jobs Every Hour provides the employer posting for each eligible listing. Display a visible
     `source_name` link to `source_url` alongside each listing and use `apply_url` for applications.
     Jobicy, Himalayas, RemoteJobs.org and Remotive retain their required links. Listings that link
     to an intermediary are discarded. Each new feed is checked at most once per hour, Remotive every six hours.
   - Direct ATS import is opt-in. Set `BRENEO_AUTHORIZED_BOARDS` only for companies authorizing reuse,
     e.g. `[{"platform":"ashby","name":"Example","handle":"example"}]`. Supported platforms are
     `greenhouse`, `lever` and `ashby`. Leave the list empty without permission.
   - jobs.ge is requested at most once every 5 seconds (its robots.txt `Crawl-delay`). Only listings not yet
     stored have their detail page opened, at most 600 per run (`JOBS_GE_MAX_DETAIL_FETCHES`, about 50
     minutes); the rest are picked up on later runs. jobs.ge has several thousand listings in these
     categories, so the first few runs are long (about 1.5 hours) until the backlog is stored. hr.ge also
     only opens detail pages for new announcements. If jobs.ge answers 403/410/429, the run stops
     requesting it; listings already seen keep their stored copy.
2. Upserts each job by `(platform, external_job_id)`, sets `is_active=True` and `last_seen_at=now`.
3. Complete employer feeds hide missing positions. An empty verified list from Jobs Every Hour
   can close positions for that employer only. Partial pages of aggregate feeds never close other listings.
4. After seven days unseen, international listings are hidden and Georgian listings follow their
   existing cleanup policy. Migration 0045 removes all retired We Work Remotely postings and hides old
   unverified international imports. Both the web service and cron must use the new code.
5. The command accepts a completed international pass with no eligible jobs. Inspect logs for failures.
6. `enrich_jobs_ai` then sends active fetched jobs (newest first) to AI for a short summary,
   concise responsibilities and qualifications, and the required / preferred skills and tools.
   Each skill must be quoted from the posting, so tools from the company blurb are not stored.
   The result is kept until the title or description changes, so each posting is summarized once;
   `fetch_jobs` does not overwrite it. The API lists a fetched job only once its summary for the current
   text is stored. AI extracts up to 20 supported required skills. A short list or an empty
   list is a completed result. The vacancy remains eligible for display and matching.
   Below five distinct required skills the skill score is null and contributes no points.
   A posting the AI fails on three times is not retried.
   - Providers: Groq's free models first, each paced to its 8K tokens/minute limit and set aside when it
     reaches its 200K tokens/day limit; then Gemini. A job is ~2.7K tokens, so Groq's free tier covers
     ~220 jobs a day and Gemini the rest. When both are used up the run stops and the remaining jobs
     are summarized on the next runs (the first backlog of several thousand jobs takes several days).
   - The run also stops after 10 failed calls in a row (bad key, removed model). `--force` regenerates everything.
7. `refresh_job_matches` then re-ranks every stored user snapshot against today's catalog and **adds**
   newly matching jobs to that user's list. Older matches stay while they still qualify. Run
   the aggregator migrations through `0048_candidate_job_views` before serving the new code.
   Deploy the aggregator first, then the authenticated view route in breneo-api and the detail-page
   event in breneoapp. Existing saves and applications are read directly. The same daily command
   expires detail-view rows after 90 days. No additional worker or external model is required.
   Scoring and refresh use only local fields and the bilingual role catalog, even when the AI
   quota has been exhausted. The normal `AI_ONLY_LISTINGS` visibility rule still applies.
   To include pending imports, use `AI_ONLY_LISTINGS=0` on **both** web and cron services.
   This also makes those imports visible in public search. Leave the default enabled if the
   public catalog must only include AI-reviewed imports. Neither mode spends tokens on matching.
   Existing profiles receive their current or latest job title on the next request from the updated
   breneo-api. Users appear here after breneo-api has
   called `POST /internal/job-matches` at least once (the snapshot is saved on that call). The list
   endpoint itself also appends new jobs the first time it is called on a new Georgia calendar day.

---

## 4. Checking that it runs

- Railway: Cron service → **Deployments** shows one run per day with logs.
- Data: `GET /api/search?sort=newest` — `fetched_at` of fetched jobs should be from the last 24 h.
- Manual run (e.g. Railway shell): `python manage.py fetch_jobs`
