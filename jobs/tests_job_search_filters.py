from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Company, Job
from .salary import salary_fields


class SalaryTests(SimpleTestCase):
    def test_source_formats(self):
        for text, expected in [
            ("$90k–$120k per year", (90000, 120000, "USD", "year")),
            ("2 000 - 3 500 ლარი თვეში", (2000, 3500, "GEL", "month")),
            ("€22.50/hour", (Decimal("22.50"), Decimal("22.50"), "EUR", "hour")),
            ("up to 5000 GEL", (None, 5000, "GEL", None)),
            ("from USD 3,000 monthly", (3000, None, "USD", "month")),
            ("Negotiable", (None,) * 4),
            ("$200 - €500", (None,) * 4),
        ]:
            with self.subTest(text=text):
                self.assertEqual(salary_fields(text, {}, ""), expected)

    def test_structured_and_description(self):
        raw = {"salary_from": 1500, "salary_to": 3000, "salary_currency": "gel", "salary_period": "monthly"}
        self.assertEqual(salary_fields(None, raw, None), (1500, 3000, "GEL", "month"))
        self.assertEqual(salary_fields(None, {}, "ხელფასი: 1500-2000 ლარი"), (1500, 2000, "GEL", None))
        for text in ["Experience 2-5 years", "salary: negotiable + 20% bonus", "Salary: 1-2 years of experience"]:
            self.assertEqual(salary_fields(None, {}, text), (None,) * 4)


@override_settings(AI_ONLY_LISTINGS=False)
class SearchTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Search Co")
        self.client = APIClient()
        self.now = timezone.now()
        clock = patch("jobs.job_search.timezone.now", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.urls = [reverse("job_search"), reverse("job-list")]

    def job(self, key, **fields):
        # Keep synthetic salary/date labels in the tech catalog.
        from .tech_roles import is_tech_role
        title = key if is_tech_role(key) else f"{key} - IT Support"
        params = dict(external_job_id=key, title=title, company=self.company, posted_at=self.now,
                      location="Tbilisi", is_active=True)
        return Job.objects.create(**(params | fields))

    def check_ids(self, expected, **params):
        for url in self.urls:
            with self.subTest(url=url, params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 200, response.content[:300])
                self.assertEqual([row["id"] for row in response.json()["results"]], [job.pk for job in expected])

    def test_combined(self):
        args = dict(skills_required=["JavaScript", "Python"], skills_preferred=["Kubernetes"],
                    role_category="backend", work_mode="remote", seniority="mid", salary="2000-3500 GEL/month")
        target = self.job("Software Developer", **args)
        for name, change in [
            ("wrong skill", {"skills_required": ["Java"]}), ("wrong city", {"location": "Batumi"}),
            ("wrong salary", {"salary": "1200 GEL/month"}), ("wrong level", {"seniority": "senior"}),
            ("wrong category", {"role_category": "frontend"}), ("wrong mode", {"work_mode": "hybrid"}),
            ("hidden", {"is_active": False}), ("wrong currency", {"salary": "2500 EUR/month"}),
            ("wrong period", {"salary": "2500 GEL/year"}),
        ]:
            self.job(name, **(args | change))
        self.check_ids([target], skills=["JS,python", "k8s"], skills_match="all", work_type="remote",
                       city="თბილისი", category="backend", level="middle", salary_min=3000,
                       salary_max=4000, salary_period="monthly", salary_currency="gel", date_posted="24h")
        self.check_ids([target], role_category="Software engineering")
        row = self.client.get(self.urls[1], {"title": "Software"}).json()["results"][0]
        self.assertEqual([row[k] for k in ("salary_min", "salary_max", "salary_currency", "salary_period", "role_family")],
                         [2000, 3500, "GEL", "month", "Software engineering"])

    def test_exact_tokens_and_aliases(self):
        java = self.job("Java engineer", skills_required=["Java"], tech_stack=["Node.js"])
        js = self.job("JavaScript developer", skills_required=["JavaScript", "C++"])
        self.check_ids([java], skills="java")
        self.check_ids([java], search="java")
        self.check_ids([js], skills="js,cpp", skills_match="all")
        self.check_ids([js], skills="C++")
        self.check_ids([java], skills="nodejs")
        self.check_ids([], skills="C")
        self.check_ids([], skills="Java,JS", skills_match="all")
        self.check_ids([js, java], skills="js,java")

    def test_skill_specificity(self):
        postgres = self.job("Engineer", skills_required=["PostgreSQL"])
        self.job("DBA", skills_required=["MySQL"])
        self.job("Designer", skills_preferred=["Illustrator"])
        self.check_ids([postgres], skills="postgres")
        self.check_ids([], skills="AI")

    def test_city_category_work_mode(self):
        london = self.job("UI Designer", location="London", workplace_type="On-site")
        self.job("Other", location="Londonderry", workplace_type="Hybrid")
        self.check_ids([london], city="London")
        self.check_ids([london], category="Design")
        self.check_ids([london], work_mode="on-site")
        self.check_ids([], work_mode="unknown")
        local = self.job("პროდუქტის დიზაინერი", location="ქუთაისი")
        self.check_ids([local], city="Kutaisi", category="Design", level="unknown")

    def test_local_titles_and_mixed_schedules(self):
        hybrid = self.job("უფროსი დეველოპერი", description="3 დღე ოფისში, 2 დღე დისტანციურად")
        remote = self.job("დეველოპერი - სტაჟირება", description="სამუშაო განრიგი: დისტანციური")
        self.job("IT სპეციალისტი", description="დისტანციური დახმარების პროგრამებთან მუშაობის გამოცდილება")
        self.check_ids([hybrid], work_mode="hybrid", level="senior")
        self.check_ids([remote], work_mode="remote")
        self.check_ids([remote], level="intern")

    def test_multiline_salary_and_bonus(self):
        job = self.job("ოპერატორი", description="თვიური ანაზღაურება: ფიქსირებული\n1000 ლარი + ბონუსი 300 ლარი")
        self.check_ids([job], salary_min=1000, salary_period="month", salary_currency="GEL")
        self.check_ids([], salary_min=1001)

    def test_hyphens_and_exclusions(self):
        target = self.job("Front-end developer")
        self.job("Front-end developer - Team Lead")
        self.check_ids([target], query='front-end -"team lead"')

    def test_overview(self):
        options = self.client.get("/api/overview/").json()["job_search"]
        self.assertIn("salary_desc", options["sort"])
        self.assertIn("3days", options["date_posted"])
        self.assertIn("skills", options["parameters"])

    def test_salary_overlap_sort_and_missing(self):
        a = self.job("A", salary="$900-$12000 monthly")
        b = self.job("B", salary="$10000 per month")
        c = self.job("C", salary="From $11000 monthly")
        d = self.job("D", salary="Negotiable")
        self.check_ids([a, c, b, d], sort="highest_salary")
        self.check_ids([a, b, c, d], sort="lowest_salary")
        self.check_ids([a, c], salary_min=11000, salary_max=11000, salary_currency="USD", salary_period="month",
                       sort="salary_desc")
        self.check_ids([d], has_salary="false")
        self.check_ids([a], sort="salary_desc", limit=1)
        a.salary = "Negotiable"
        a.save(update_fields=["salary"])
        self.check_ids([c, b], has_salary="true")

    def test_currency_period_groups(self):
        annual = self.job("Annual", salary="$80000/year")
        hourly = self.job("Hourly", salary="$15/hour")
        local = self.job("Local", salary="2400 ლარი")
        self.check_ids([local, hourly, annual], sort="salary_desc")
        self.check_ids([local], salary_period="unknown", salary_currency="GEL")
        self.check_ids([annual], salary_period="year", salary_currency="USD")

    def test_rolling_dates(self):
        jobs = [self.job(str(hours), posted_at=self.now - timedelta(hours=hours))
                for hours in (0, 24, 25, 72, 73, 168, 169, 720, 721)]
        undated = self.job("unknown", posted_at=None)
        future = self.job("future", posted_at=self.now + timedelta(hours=2))
        for date, count in [("24h", 2), ("3days", 4), ("week", 6), ("month", 8)]:
            self.check_ids(jobs[:count], date_posted=date, sort="date")
        self.check_ids([future, *jobs, undated], date_posted="all", sort="date")

    def test_relevance_before_pagination(self):
        a = self.job("Python Engineer", skills_required=["Python", "Django"], posted_at=self.now-timedelta(days=2))
        b = self.job("Senior Python Engineer", skills_required=["Python"], posted_at=self.now-timedelta(days=1))
        c = self.job("Support Engineer", description="Software team seeks a Python Engineer", skills_required=["Python"])
        self.check_ids([a, b, c], query="Python Engineer", sort="relevance")
        self.check_ids([a, c, b], skills="Django,python", sort="relevance")
        self.check_ids([a], skills="Django,python", sort="relevance", limit=1)
        self.check_ids([c, b, a], query="Python Engineer", sort="date")

    def test_relevance_prioritizes_required_skills(self):
        required = self.job("Required", skills_required=["Python"], posted_at=self.now - timedelta(hours=1))
        preferred = self.job("Optional", skills_preferred=["Python"])
        self.check_ids([required, preferred], skills="Python", sort="relevance")
        self.check_ids([preferred, required], skills="Python", sort="date")

    def test_invalid(self):
        for params in ({"salary_min": "-1"}, {"salary_max": "NaN"}, {"salary_min": 20, "salary_max": 2},
                       {"salary_period": "decade"}, {"work_type": "invalid"}, {"skills_match": "bad"},
                       {"date_posted": "never"}, {"sort": "raw"}, {"has_salary": "false", "salary_min": 0}):
            for url in self.urls:
                with self.subTest(url=url, params=params):
                    self.assertEqual(self.client.get(url, params).status_code, 400)
