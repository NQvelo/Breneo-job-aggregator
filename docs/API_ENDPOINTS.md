# API endpoints

**This file describes only the job-aggregator service.** If the frontend also talks to Breneo-api, use two distinct base URLs — see **`docs/frontend-dual-base-url-prompt.txt`**.

Base URL: your deployment origin (e.g. `https://breneo-job-aggregator.up.railway.app`).

- **Human-readable page:** `/` (HTML)
- **Machine-readable index:** `GET /api/overview/` (JSON, same information structured)

OpenAPI: `/api/schema/` · Swagger: `/api/docs/` · ReDoc: `/api/redoc/`

---

## Meta & docs

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health/` | Liveness check; returns plain `ok` (no DB). |
| GET | `/api/overview/` | JSON list of all routes (this document, structured). |
| GET | `/api/schema/` | OpenAPI schema. |
| GET | `/api/docs/` | Swagger UI. |
| GET | `/api/redoc/` | ReDoc. |

---

## Jobs (public / legacy)

Employers can provide `skills_required` when creating or editing a job. Imported and manual jobs with fewer than five distinct required skills remain searchable, matchable, saveable and open for applications under the usual eligibility rules. Internal matching returns `skills_percent: null` for those jobs and awards no skill points. The threshold is available as `job_search.minimum_skills_for_score` in the API overview.

Both list endpoints accept `skills`, `skills_match`, `work_mode`, `city`, `role_category`, `seniority`, `salary_min`, `salary_max`, `salary_currency`, `salary_period`, `has_salary`, `date_posted` and `sort`. See [filter options, ordering and request examples](../FRONTEND_FILTERING_AND_SEARCH_PROMPT.md).

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/` | Active jobs grouped by company. |
| GET | `/api/search` | Search and filter jobs (many query params; see site `/` for filter tables). |
| GET | `/api/job-details` | Job detail by id / external reference (see backend for query params). |
| GET | `/api/v1/jobs/` | Paginated job list (filters, `search`, `sort`, pagination). |
| GET | `/api/v1/jobs/{id}/` | Single job by primary key. |

---

## Companies & industries (public)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/industries/` | List industries (`id`, `name`). |
| GET | `/api/companies` | Company + jobs via query `?name=`. |
| GET | `/api/companies/{company_name}` | Company + jobs; `company_name` is URL-encoded in the path. |

---

## Operations

| Method | Path | Description |
|--------|------|-------------|
---

## Job applications

**Auth:** `X-Application-Key` + `external_user_id`. Envelope: `{ success, message, data }`.

Application status values are `saved`, `applied`, `in_review`, `interview`, and `done`.
Saving creates a `saved` row; applying changes it to `applied`; recording an employer
CV view moves an `applied` application to `in_review` without regressing later statuses.
Confirm external application submission only after the user confirms it. These endpoints
require a trusted BFF; the browser must not receive the `X-Application-Key`.
Saved-only rows have `applied_at: null`; use `created_at` to display when they were saved.

| Methods | Path | Description |
|---------|------|-------------|
| POST, DELETE | `/api/jobs/{job_id}/save` | Save a job or remove a saved-only job. |
| POST | `/api/jobs/{job_id}/apply` | Apply to employer job. |
| POST | `/api/jobs/{job_id}/application/confirm-external` | Mark external apply as applied after user confirmation. |
| PATCH | `/api/jobs/{job_id}/application/status` | Update your own status (`saved`, `applied`, `in_review`, `interview`, `done`). Body: `{"status":"interview"}`. |
| DELETE | `/api/jobs/{job_id}/application` | Withdraw application. |
| GET | `/api/users/me/applications?status=saved` | List saved jobs; omit `status` to list all. Also supports `applied`, `in_review`, `interview`, `done`. |
| GET | `/api/users/me/applications` | My applications (includes status and `employer_viewed_cv`). |
| GET | `/api/jobs/{job_id}/applicants` | Recruiter applicants (`X-Employer-Key`). |

---

## CV view tracking

See **`GET /api/overview/`** field `cv_view_workflow` for the full step-by-step flow.

| Methods | Path | Who | Description |
|---------|------|-----|-------------|
| POST | `/api/jobs/{job_id}/applicants/{applicant_user_id}/cv-view` | Employer | Record/increment view |
| GET, POST | `/api/jobs/{job_id}/applicant-cv-views` | Employer | List / create rows |
| GET, PATCH, DELETE | `/api/jobs/{job_id}/applicant-cv-views/{cv_view_id}` | Employer | CRUD one row |
| GET | `/api/users/me/cv-views` | Applicant | List my CV views |
| GET, PATCH | `/api/users/me/cv-views/{cv_view_id}` | Applicant | Get / acknowledge |

---

## Employer

**Auth:** `X-Employer-Key: <EMPLOYER_POST_SECRET>` **or** Django session user in group **Employer**.  
Do not expose the secret in browser clients; call from Breneo backend (BFF).

Company **detail / members** routes use the numeric **`company_id`** (primary key) in the path.

| Methods | Path | Description |
|---------|------|-------------|
| GET, POST | `/api/employer/companies` | GET: list (`?search=`, `?external_user_id=` / `staff_user_id`). POST: create company. |
| GET | `/api/employer/companies/for-user` | Companies for a user (`?external_user_id=` required). |
| GET, PUT, PATCH | `/api/employer/companies/{company_id}` | Company detail / full or partial update. Optional `?external_user_id=` for scoped access. |
| POST, DELETE | `/api/employer/companies/{company_id}/members` | Add/remove staff. Profile fields + `status` (`pending` \| `member` \| `admin`) on POST. DELETE requires admin. |
| GET, POST | `/api/employer/staff-memberships` | List (`?company_id=`, `?external_user_id=`). POST: profile fields + `status` (first member auto `admin`). |
| GET, PUT, PATCH, DELETE | `/api/employer/staff-memberships/{id}` | Membership CRUD. `status`: pending, member, admin. DELETE requires admin. |
| GET, POST | `/api/employer/jobs` | GET: list (`?company_id=` or `?company=`). POST: create job. |
| GET, PATCH, POST, DELETE | `/api/employer/jobs/{job_id}` | Job CRUD; POST mirrors PATCH; optional `?company_id=` to scope. |
| POST | `/api/jobs/parse-description` | Parse job description via Gemini. |

---

## Source of truth

The JSON served by **`GET /api/overview/`** is generated from `jobs/api_overview.py` (`API_GROUPS`). Update that module when routes change, then align this markdown if needed.
