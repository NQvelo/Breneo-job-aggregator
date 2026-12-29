# Job filtering and search

Both `GET /api/search` and `GET /api/v1/jobs/` use the same filters and sort order. Use `GET /api/overview/` → `job_search` for option values. Submit option codes, keeping translated labels in the UI. Reset pagination on a filter change.

## Publication and matching

A job with fewer than five distinct normalized required skills remains visible in search and matching. Keep confirmed skills searchable. When `skills_percent` is `null`, omit the skill indicator. A numeric `0` is a measured mismatch and should remain distinct. Keep the server's `match_percent`. The server weights skills, profession, experience and industry at 35/30/21/14 and redistributes missing weights when skills or profession can be compared. Hide null components, including `profession_percent`. Recommendations require a professional or skill match and a minimum total of 35%. The five-skill threshold applies to the job. An empty user skill list leaves the skills component unknown.

## Filters

Different filters are combined with AND. Within a multi-select, send CSV or repeated keys. Values in a single filter use OR unless `skills_match=all`. Omit unselected filters. Encode with `URLSearchParams` so that e.g. C++ becomes `C%2B%2B` and Data & AI becomes `Data+%26+AI`.

| Parameter | Meaning |
| --- | --- |
| `query` or `search` | Text in titles and exact skills. Supports quoted phrases, OR and exclusions. `title_filter` takes precedence. |
| `title`, `company` | Multi-select. Case-insensitive fragments. |
| `skills` | Multi-select. Whole entries from required skills, preferred skills and technology stack. Catalog aliases such as JS and JavaScript count once. |
| `skills_match` | `any` (default) or `all`. |
| `work_mode` or `work_type` | Multi-select. `remote`, `onsite`, `hybrid`, `unknown`. |
| `city` | Multi-select. Exact place, with Georgian and English city names. Overrides legacy substring `location`. |
| `country`, `location_country` | Multi-select. Georgia denotes the country. Use Georgia (USA) for the state. |
| `role_category` or `category` | Multi-select. Accepts a role code such as `backend` or a family such as `Software engineering`. |
| `seniority` or `level` | Multi-select. `intern`, `junior`, `mid`, `senior`, `lead`, `unknown`. |
| `has_salary` | `true` for a known amount, `false` for undisclosed or unparseable pay. |
| `salary_currency` | One currency code such as `GEL`, `USD`, `EUR`, or `unknown`. |
| `salary_period` | `hour`, `day`, `week`, `month`, `year`, or `unknown`. |
| `salary_min`, `salary_max` | Inclusive overlap with an advertised range. A one-sided offer uses its single disclosed amount. Missing pay is excluded. |
| `date_posted` | `all` (default), `month` (30 days), `week` (7 days), `3days` (72 hours), `24h` (rolling day). Legacy `today` starts at UTC midnight. Restricted windows use posted_at and exclude missing and future dates. |
| `recent` | `true` restricts import time (fetched_at) to the last 24 hours. |
| `exclude_job_ids` | Job IDs to omit, CSV or repeated. |

When setting a salary range, send both currency and period to target one group. Without a selected unit the same numeric bounds apply independently to each group. No conversion is performed. Use `salary` for the original text. The numeric fields `salary_min`, `salary_max` and unit fields `salary_currency`, `salary_period` may be null. Treat unknown amounts and units as missing information.

## Sorting

| UI label | sort | Ordering |
| --- | --- | --- |
| რელევანტურობით | `relevance` | Default. Exact title, number of title terms, number of matched selected skills, then required skill matches. Falls back to date. |
| თარიღით | `date` | Newest published first. |
| უმაღლესი ხელფასი | `salary_desc` | Highest advertised upper bound first within each currency and period. |
| ყველაზე დაბალი ხელფასი | `salary_asc` | Lowest advertised lower bound first within each currency and period. |

Salary groups are ordered by currency then period. Unknown units follow known units. Missing amounts are last in both directions. Break ties by posted_at, fetched_at and ID. Existing `newest`, `oldest`, `recently_fetched`, `-posted_at`, `posted_at`, `title` and `-title` remain supported. Invalid sort, date, mode, level or salary inputs return HTTP 400.

## Pagination and responses

- `/api/search` accepts `page` and `num_pages` (page size) or `offset` and `limit`. It returns `results`, normalized `filters` and `pagination` with total_results, total_pages, has_next and has_previous.
- `/api/v1/jobs/` accepts `page` and `limit`, plus optional CSV `fields`. It returns `results`, `pagination` with current, limit, total_pages and total_items, and the X-Total-Count header.
- Both default to 20 results with a maximum of 100. Filtering and ordering happen before pagination. Keep the server order.

```http
GET /api/search?skills=Python,Django&skills_match=all&city=Tbilisi&work_mode=hybrid,remote&role_category=backend&seniority=mid,senior&salary_currency=GEL&salary_period=month&salary_min=2500&date_posted=week&sort=salary_desc
GET /api/v1/jobs/?skills=React,TypeScript&work_mode=remote&date_posted=3days&sort=relevance&page=1&limit=20
```

## Server-to-server profile search

`POST /internal/job-matches/search` keeps `skills` and `seniority` for the profile. Send `jobSkills` and `jobSeniority` for explicit job filters. The public filter names also work except for those reserved profile fields. Camel-case equivalents include `skillsMatch`, `workMode`, `roleCategory`, `salaryMin`, `salaryMax`, `salaryCurrency`, `salaryPeriod`, `hasSalary` and `datePosted`. Relevance orders matches by profile score. Jobs with no skill score can appear even when the total is zero. Other sort modes keep the selected ordering across both scopes. The internal key belongs on the server.
