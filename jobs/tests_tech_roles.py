from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from .ai_job_enrichment import ai_pending_q
from .match_candidates import candidate_jobs
from .models import Company, Job, JobApplication, visible_jobs_q
from .tech_roles import is_tech_role, may_be_tech_role

CASHIER = "ლიბერთი ბანკის მობილური ფილიალის მოლარე-ოპერატორი - სენაკი"


class TechRoleTests(SimpleTestCase):
    def test_specific_technical_roles_in_either_language(self):
        for title in (
            "ლიბერთი ბანკის პროგრამისტი", "ბანკის მობილური აპლიკაციის დეველოპერი",
            "UI/UX დიზაინერი", "UX Designer", "Senior Full Stack .NET+Angular", "IT სპეციალისტი",
            "IT Junior AD Administrator", "ქსელური უსაფრთხოების ინჟინერი", "AI მობილური დეველოპერი",
            "მონაცემთა ანალიტიკოსი", "Network Engineer", "QA Automation Engineer",
            "HIS/ERP კლინიკის ელექტრონული პროგრამის ადმინისტრატორი", "Cloud Platform Engineer",
            "IT Project Manager", "Software Engineer", "Product Manager - Postgres",
            "Application Support", "L2 Trading სისტემის ადმინისტრატორი", "სისტემის ანალიტიკოსი",
            "IT პროექტებისა და განვითარების მენეჯერი", "IT ინფრასტრუქტურის მართვის განყოფილების სტაჟიორი",
            "პროგრამული უზრუნველყოფის ხარისხის მართვის სპეციალისტი", "მობილური აპლიკაციის დიზაინერი",
            "გაყიდვების მონაცემთა ანალიტიკოსი", "ბუღალტრული პროგრამის დეველოპერი", "IT ტექნიკოსი",
            "Backend Engineer – Marketing Platform", "Software Developer – Driver Apps",
            "1C პროგრამისტი", "Power BI Developer", "Systems Analyst", "SOC Engineer",
        ):
            with self.subTest(title=title):
                self.assertTrue(may_be_tech_role(title))
                self.assertTrue(is_tech_role(title))

    def test_non_tech_titles_cannot_qualify_by_company_or_incidental_tools(self):
        for title in (
            CASHIER, "მოლარე-ოპერატორი", "Data Entry Operator", "IT Recruiter", "Software Sales Manager",
            "ფილიალის მენეჯერი", "Software Company Accountant", "Customer Support Agent", "მრჩეველი",
            "Business Developer", "HVAC Engineer", "MEP ინჟინერი", "მექანიკური სისტემების ინჟინერი", "Registered Nurse", "ფიზიკური უსაფრთხოების სპეციალისტი",
            "გათბობისა და ვენტილაციის სისტემების სპეციალისტი", "Digital Marketing Manager", "",
            "Marketing Specialist", "გაყიდვების მენეჯერი", "IT Sales Engineer", "სესხების ექსპერტი",
            "მოლარე UI/UX", "სამედიცინო აპარატურის ინჟინერი (სტაჟირება)",
        ):
            with self.subTest(title=title):
                self.assertFalse(is_tech_role(title, "A software development company using Python, AWS and Git."))

    def test_ambiguous_roles_need_technical_work(self):
        self.assertTrue(is_tech_role("Pre-Sales ინჟინერი", "ქსელის კონფიგურაცია, Cisco და VPN"))
        self.assertFalse(is_tech_role("HR მენეჯერი, ვებ-ადმინისტრატორი", "სოციალური გვერდის მართვა"))
        self.assertTrue(is_tech_role("ვებ-ადმინისტრატორი", "Nginx, DNS"))
        self.assertTrue(may_be_tech_role("პირველი დონის ტექნიკური მხარდამჭერი"))
        self.assertTrue(is_tech_role("პირველი დონის ტექნიკური მხარდამჭერი", "Active Directory, VPN"))
        self.assertFalse(is_tech_role("პირველი დონის ტექნიკური მხარდამჭერი", "ტელეფონით კონსულტაცია"))
        self.assertFalse(is_tech_role("პროექტების მენეჯერი", "მომხმარებლისთვის ციფრული პროდუქტების გაცნობა"))
        self.assertFalse(is_tech_role("აპლიკაციის ტესტერი", "დაეხმარე ბიზნესს ანგარიშის გახსნაში"))
        self.assertTrue(is_tech_role("აპლიკაციის ტესტერი", "ტესტირების სცენარების დაწერა და ხარვეზების პოვნა"))
        self.assertFalse(is_tech_role("Project Manager", "Our software company is opening offices"))
        self.assertFalse(is_tech_role("Project Manager", "Agile/Scrum preferred. Use software such as P6."))
        self.assertTrue(is_tech_role("Project Manager", "Lead software development sprints"))
        self.assertFalse(is_tech_role("Engineer", "Excel, Word, email"))
        self.assertTrue(is_tech_role("Engineer", "Develop with Python and Docker"))


@override_settings(AI_ONLY_LISTINGS=False, INTERNAL_API_KEY="tech-tests")
class TechPublicationTests(TestCase):
    def test_search_details_and_match_pool_use_the_same_policy(self):
        bank = Company.objects.create(name="ლიბერთი ბანკი")
        tech = Company.objects.create(name="Canonical")
        def post(company, title, key):
            return Job.objects.create(company=company, title=title, platform="employer",
                                      external_job_id=key, location="Tbilisi", location_country="Georgia")

        keep = post(bank, "Backend Developer", "dev")
        design = post(bank, "UI/UX დიზაინერი", "design")
        cashier = post(bank, CASHIER, "branch")
        post(tech, "Accountant", "finance")
        client = APIClient()
        for url in ("job_search", "job-list"):
            results = client.get(reverse(url)).json()["results"]
            self.assertEqual({j["id"] for j in results}, {keep.pk, design.pk})
        self.assertEqual(client.get(reverse("job_details"), {"job_id": cashier.pk}).status_code, 404)
        self.assertEqual(set(candidate_jobs("georgia", "unknown", []).values_list("pk", flat=True)),
                         {keep.pk, design.pk})
        response = client.post("/internal/job-matches/one", {
            "userId": "demo", "profileVersion": "1", "profession": "Cashier", "jobId": cashier.pk,
        }, format="json", HTTP_X_INTERNAL_KEY="tech-tests")
        self.assertEqual(response.status_code, 404)

    def test_edit_reclassifies_without_losing_history(self):
        org = Company.objects.create(name="Bank")
        job = Job.objects.create(company=org, platform="jobs.ge", title="Developer",
                                 external_job_id="sample", description="Software development")
        application = JobApplication.objects.create(job=job, external_user_id="demo")
        job.title = CASHIER
        job.save(update_fields=["title"])
        self.assertFalse(Job.objects.filter(visible_jobs_q()).exists())
        self.assertFalse(Job.objects.filter(ai_pending_q()).exists())
        self.assertTrue(JobApplication.objects.filter(pk=application.pk).exists())
        job.title = "Project Manager"
        job.save(update_fields=["title"])
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())
        job.description = "Facilities and renovations"
        job.save(update_fields=["description"])
        self.assertFalse(Job.objects.filter(visible_jobs_q()).exists())

    def test_recheck_defaults_to_preview_and_converges(self):
        from io import StringIO
        from django.core.management import call_command

        company = Company.objects.create(name="Example")
        wrong = Job.objects.create(company=company, title="MEP ინჟინერი", platform="employer",
                                   external_job_id="mep")
        Job.objects.filter(pk=wrong.pk).update(is_tech_role=True)
        call_command("recheck_tech_roles", stdout=StringIO())
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())
        call_command("recheck_tech_roles", apply=True, stdout=StringIO())
        self.assertFalse(Job.objects.filter(visible_jobs_q()).exists())
        check = StringIO()
        call_command("recheck_tech_roles", stdout=check)
        self.assertIn("admit=0 exclude=0", check.getvalue())
