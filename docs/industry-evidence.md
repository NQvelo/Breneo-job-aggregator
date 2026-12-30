# Industry classification

The employer catalog uses the full normalized name, including any business unit.
Check the specific business before adding an alias. A parent, an insurer and a
leasing subsidiary can have different sectors. The API uses the same catalog
for employment history, so a publisher or an agency must never stand in for a
client. Keep the app alias JSON synchronized with ALIASES and UNKNOWN.

## Examples of primary sources

| Business | Industry | Evidence |
| --- | --- | --- |
| TBC Leasing | lending | [Leasing products](https://www.tbcleasing.ge/products/produce-georgia) |
| Georgian Card | payments | [Company overview](https://gc.ge/about-us/our-company/) |
| UGT Cloudforce | cloud | [UGT services](https://ugt.ge/en/services-en/en-services-cloud-services/) |
| GT Motors | automotive | [Company profile](https://gtmotors.ge/en/about/) |
| TAV Georgia | aviation | [Airport operator](https://tbilisiairport.com/en-EN/about-tav-airport/page/history) |
| Nena | food and beverage | [KTW production](https://ktwgroup.ge/nena/) |
| Telmico | energy | [Company overview](https://www.telmico.ge/ge/kompaniis-shesakheb-3) |
| Orkin Georgia | pest control | [Services](https://www.orkin.ge/en) |
| Elehear | medtech | [Hearing aids](https://elehear.com/) |
| AUTO.GE, HOME.GE | marketplace | [Vehicle listings](https://www.auto.ge/en/index/) and [property listings](https://www.home.ge/terms-of-use.html) |

Other clues come from employer introductions and specific roles in public job
postings. The business_name, business_text and specialist_title signals are
local to the job. They cannot supply a sector for another job through history.
Leave ambiguous sectors empty. Never use a benefits provider, a prior job
requirement or a customer's business as the employer sector.

## Updating missing visible jobs

Run `python manage.py backfill_industry_tags --missing-visible --dry-run`.
Review the proposed changes and use `--expect-plan DIGEST` in place of
`--dry-run` to apply the same job IDs, tags and evidence sources atomically.
Only the two industry columns are written. Repeat the dry run to check for
zero changes, then run `python manage.py refresh_job_matches`.
