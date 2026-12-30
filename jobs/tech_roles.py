"""Offline admission rules for the public catalog, independent of employer sector."""
import re
import unicodedata


def _terms(*patterns):
    return re.compile(r"\b(?:" + "|".join(patterns) + r")\b")


# A technology vendor, office tool, "mobile" branch or employer industry is
# insufficient. Even a stack in the description must not qualify unrelated jobs.
_OTHER = _terms(
    r"cashier|teller|nurse|accountant|recruiter|account executive|sales representative",
    r"it sales|sales manager|marketing manager|business development|business developer|real estate|civil engineer|mechanical engineer",
    r"sales development|customer success|account manager|construction|warehouse worker|physical security|food safety|tender|social media|brand rep",
    r"მოლარ\w*|კასირ\w*|მობილური ფილიალ\w*|საკრედიტო ოფიც\w*|ინკასატორ\w*",
    r"ბუღალტერ(?:ი|ის|ები)?|(?:გაყიდვ\w*|მარკეტინგ\w*) (?:მენეჯერ\w*|სპეციალისტ\w*)|რეკრუტერ\w*|მრჩეველ\w*|ექთან\w*|მძღოლ\w*",
    r"სამედიცინო აპარატურ\w*|industrial engineer|control systems engineer|საკონტროლო საზომი",
    r"mep|hvac|ventilation|plumbing|electrical systems|fire protection|"
    r"მექანიკურ\w*|ელექტრომექანიკ\w*|სანტექნიკ\w*|წყალარინებ\w*|ხანძარ\w*|ელექტრიკოს\w*|ვენტილაცი\w*|წყალმომარაგებ\w*|გათბობ\w*|დაბალი ძაბვის|"
    r"სახანძრო|ტურიზმ\w*|სასწავლო კურსი|უძრავი ქონებ\w*|მშენებელ\w*",
    r"ტენდერ\w*|სამშენებლო|მშენებლობ\w*|ფიზიკური უსაფრთხოებ\w*|სურსათის|დისტრიბუცი\w*",
)
# Business domains can qualify a specific technical job, e.g. "Sales Data Analyst".
_BUSINESS = _terms(r"driver|marketing|(?<!pre )sales|სესხ\w*|ბუღალტრულ\w*|გაყიდვ\w*|მარკეტინგ\w*")
_SPECIFIC = _terms(
    r"(?:software|backend|front ?end|back end|full ?stack|data|mobile|web|database|qa|platform) "
    r"(?:engineer|developer|analyst|scientist|architect|administrator)|ui ux|ux ui",
    r"პროგრამისტ\w*|დეველოპერ\w*|(?:მონაცემთა|მონაცემების) (?:ანალიტიკოს\w*|ინჟინერ\w*)",
)
_CLEAR = _terms(
    _SPECIFIC.pattern,
    r"(?:application|software|desktop|erp|sap|database|system|network|infrastructure) support|"
    r"systems? analyst|business systems? analyst|solutions? architect|technical product manager|"
    r"noc (?:engineer|analyst)|soc engineer|network technician|etl developer|data engineer|"
    r"(?:power bi|tableau|1c|1с|odoo|vue js|nodejs|react native|unity|scala|kotlin|golang|ai automation|prompt) "
    r"(?:developer|engineer|programmer|დეველოპერ\w*|პროგრამისტ\w*)",
    r"(?:სისტემის|სისტემების|სისტემური|სისტემათა) (?:ანალიტიკოს\w*|ადმინისტრატორ\w*)|"
    r"(?:აპლიკაცი\w*|პროგრამული უზრუნველყოფის|პროგრამული სისტემ\w*) (?:მხარდაჭერ\w*|მხარდამჭერ\w*|დიზაინერ\w*|ხარისხის (?:მართვ\w*|უზრუნველყოფ\w*|კონტროლ\w*))|"
    r"ვებდიზაინერ\w*|ჰელპდესკ\w*|სერვისდესკ\w*|"
    r"it (?:პროექტებისა და განვითარების|ინფრასტრუქტურის (?:მართვის )?(?:განყოფილების )?) ?(?:მენეჯერ\w*|სტაჟიორ\w*|ხელმძღვანელ\w*)|"
    r"(?:ხელოვნური ინტელექტის|claude ai) (?:ექსპერტ\w*|ლიდ\w*|სპეციალისტ\w*)|"
    r"ოპტიკური ქსელის (?:მემონტაჟე|ტექნიკოს\w*)|(?:pos ტერმინალების|ბანკომატების) ტექნიკოს\w*",
    r"(?:software|firmware|embedded|web|mobile|ios|android|game|application|applications|database|api|blockchain) "
    r"(?:development )?(?:engineer\w*|developer\w*|architect\w*|programmer\w*|tester\w*|lead|development)",
    r"front ?end|back ?end|full ?stack|programmer|sdet|(?:manual |automation )?qa (?:engineer|tester|automation|lead)",
    r"(?:python|java|golang|go|rust|javascript|typescript|php|ruby|react|angular|flutter|kotlin|swift|node js|"
    r"net|csharp|cpp|laravel|django|sap|salesforce|sql|wordpress) (?:software )?(?:engineer|developer|programmer|დეველოპერ\w*)",
    r"^(?:(?:senior|junior|mid|lead) )?developer$|developer relations engineer|developer advocate|engineering productivity engineer",
    r"tech lead|devops|devsecops|mlops|sre|site reliability|finops engineer|database administrator|sysadmin|dba|cto|cio|ciso",
    r"(?:cloud|network|systems?|platform|cybersecurity|security|infrastructure|linux|storage|kubernetes) "
    r"(?:security )?(?:engineer\w*|administrat\w*|architect\w*)",
    r"cyber ?security|infosec|appsec|information security|soc analyst|penetration tester",
    r"data (?:scientist|science|engineer\w*|analyst\w*|architect|analytics|platform|warehouse|api)|"
    r"business intelligence|bi (?:developer|analyst)|machine learning|(?:ai|ml|nlp|llm) (?:engineer|developer|researcher|architect)",
    r"ui ux|ux ui|(?:ui|ux) (?:designer|engineer|researcher|lead|developer|დიზაინერ\w*)|user experience designer|user interface designer|product designer|პროდუქტის დიზაინერ\w*|web designer|interaction designer",
    r"(?:it|ict|აიტი|აი ტი|ინფორმაციული ტექნოლოგიების|საინფორმაციო ტექნოლოგიების) "
    r"(?:(?:junior|senior|ad|project|business|technical|ტექნიკური|პროექტების|პროექტის|სისტემების|ინფრასტრუქტურის) )*"
    r"(?:support|specialist|manager|administrator|engineer|director|technician|help desk|analyst|intern|"
    r"სპეციალისტ\w*|მენეჯერ\w*|მხარდაჭერ\w*|მხარდამჭერ\w*|ტექნიკოს\w*|ადმინისტრატორ\w*|ინჟინერ\w*|ხელმძღვანელ\w*|სტაჟიორ\w*)",
    r"პროგრამისტ\w*|დეველოპერ(?:ი|ის|ები)?|პროგრამული უზრუნველყოფის (?:ინჟინერ\w*|ტესტ\w*|არქიტექტორ\w*)",
    r"(?:პროგრამული|ვებ) (?:ტესტერ\w*|დიზაინერ\w*)|ტესტირების ავტომატიზაცი\w*",
    r"it helpdesk|სერვის დესკ\w*|ჰელპ დესკ\w*",
    r"კიბერუსაფრთხ\w*|(?:ქსელური|ინფორმაციული|საინფორმაციო) უსაფრთხოებ\w*",
    r"(?:ქსელის|ქსელების|სისტემური|სისტემების|ქსელური სისტემების|მონაცემთა ბაზების|workp(?:l)?ace systems) "
    r"(?:ინჟინერ\w*|ადმინისტრატორ\w*|სპეციალისტ\w*)",
    r"(?:მონაცემთა|მონაცემების) (?:ანალიტიკოს\w*|ინჟინერ\w*|მეცნიერ\w*|ანალიზ\w*)|"
    r"მანქანური სწავლებ\w*|ხელოვნური ინტელექტის ინჟინერ\w*",
    r"(?:erp|crm|sap) (?:\w+ ){0,3}(?:administrator|developer|consultant|ადმინისტრატორ\w*|კონსულტანტ\w*)",
)
# Ambiguous positions need evidence of the technical work as well.
_AMBIGUOUS = _terms(
    r"ვებ ?ადმინისტრატორ\w*|web administrator|სისტემური მხარდაჭერ\w*|"
    r"საბანკო სისტემის კონსულტანტ\w*|ტექნიკური მხარდამჭერ\w*|მონიტორინგის სპეციალისტ\w*|"
    r"ხელოვნური ინტელექტისა და \w+ მენეჯერ\w*|საიტ მენეჯერ\w*|დომეინის ლიდერ\w*|"
    r"ტექნიკური დახმარებ\w*|ტექნიკური სერვის\w*|(?:erp|crm|sap|1c) (?:specialist|სპეციალისტ\w*)|"
    r"(?:implementation|integration|support) specialist|product analyst|systems? consultant",
    r"engineer\w*|member of technical staff|technical lead|architect|qa|quality assurance|tester|"
    r"(?:product|project|engineering) (?:manager|owner|lead)|scrum master|business analyst|"
    r"technical support|service desk|help ?desk|ai native operations",
    r"აპლიკაცი\w* ტესტერ\w*|ინჟინერ\w*|ტექნიკური მხარდაჭერ\w*|ბიზნეს ანალიტიკოს\w*|"
    r"(?:პროდუქტის|პროექტის|პროექტების) (?:მენეჯერ\w*|ხელმძღვანელ\w*)|ტესტერ\w*",
)
_DOMAIN = _terms(
    r"software|devops|saas|cloud|database|web application|mobile app|ai data|postgres\w*|olap|data api|"
    r"api development|spark|auth|kubernetes|linux|app development|software testing|cybersecurity|"
    r"dns|web server|nginx|სერვერების ადმინისტრირებ\w*|სისტემური ადმინისტრირებ\w*|ქსელის კონფიგურაცი\w*|"
    r"(?:it|აიტი) (?:ინფრასტრუქტურ\w*|მხარდაჭერ\w*|სერვის\w*)|პროგრამული უზრუნველყოფ\w*|მობილური აპლიკაცი\w*|კომპიუტერული ქსელ\w*|ციფრული პროდუქტ\w* (?:შემუშავებ\w*|განვითარებ\w*)",
)
_STACK = _terms(
    r"python|javascript|typescript|java|react|node js|git|sql|docker|aws|gcp|azure|"
    r"rest api|tcp ip|vpn|active directory|windows server|cisco|microservices|"
    r"power bi|tableau|etl|mysql|oracle|figma|graphql|jira|postman|selenium|vmware|lan|wan|mikrotik",
)


_TESTING = _terms(r"bug\w*|test cases?|regression|jira|qa|ხარვეზ\w*|ბაგებ\w*|ტესტირების სცენარ\w*")
_DELIVERY = _terms(
    r"sdlc|software development|software engineering|software delivery|engineering teams?|"
    r"mobile app development|platform development|web development|software products?|"
    r"(?:digital|saas) product(?:s| delivery| development)?|it projects?|telecommunications projects?|"
    r"(?:პროგრამული უზრუნველყოფის|ციფრული პროდუქტ\w*|მობილური აპლიკაცი\w*) (?:შემუშავებ\w*|განვითარებ\w*)",
)
_MANAGEMENT = _terms(r"project manager|product manager|პროექტ\w* მენეჯერ\w*|პროდუქტის მენეჯერ\w*")


def _normalize(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = text.replace("c++", "cpp").replace("c#", "csharp")
    return re.sub(r"[\W_]+", " ", text).strip()


def may_be_tech_role(title):
    """Cheap prefilter before spending a source's per-run detail budget."""
    name = _normalize(title)
    return _title_eligible(name) and bool(_CLEAR.search(name) or _AMBIGUOUS.search(name))


def _title_eligible(name):
    return bool(name and not _OTHER.search(name) and (not _BUSINESS.search(name) or _SPECIFIC.search(name)))


def is_tech_role(title, description=None):
    name = _normalize(title)
    if not _title_eligible(name):
        return False
    if _CLEAR.search(name):
        return True
    if not _AMBIGUOUS.search(name):
        return False
    body = _normalize((description or "")[:6000])
    if re.search(r"აპლიკაცი\w* ტესტერ", name):
        return bool(_TESTING.search(body))
    if _DOMAIN.search(name):
        return True
    if _MANAGEMENT.search(name):
        return bool(_DELIVERY.search(body))
    return bool(_DOMAIN.search(body) or len(set(_STACK.findall(body))) >= 2)
