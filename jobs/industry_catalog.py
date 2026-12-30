"""Offline industry vocabulary shared by the matching and candidate services."""
import re

# The keys are the same tags used by the match scorer. A role is not an employer's sector.
_GROUPS = {
    "banking": "bank|banks|საბანკო|ბანკი|ბანკები|საბანკო სექტორი|საბანკო მომსახურება|საბანკო საქმე",
    "fintech": "ფინტექი|ფინანსები|საფინანსო სექტორი|ფინანსური მომსახურება|finance|financial services|fs",
    "payments": "გადახდები|საგადახდო მომსახურება|payment processing",
    "insurance": "დაზღვევა|სადაზღვევო|სადაზღვევო სექტორი",
    "retail": "საცალო ვაჭრობა|რითეილი|საცალო გაყიდვები|retail trade|retail tech",
    "e-commerce": "ელექტრონული კომერცია|ონლაინ ვაჭრობა|ecommerce|e commerce",
    "marketplace": "მარკეტპლეისი|market place",
    "technology": "ტექნოლოგიები|ტექნოლოგია|საინფორმაციო ტექნოლოგიები|ინფორმაციული ტექნოლოგიები|ტექნოლოგიური სექტორი|აიტი|it|tech|information technology|software|software development",
    "saas": "software as a service",
    "cloud": "cloud computing|ღრუბლოვანი სერვისები",
    "telecom": "ტელეკომუნიკაცია|ტელეკომუნიკაციები|კავშირგაბმულობა|telecommunications|telecommunication",
    "healthcare": "სამედიცინო მომსახურება|ჯანდაცვა|მედიცინა|ჯანმრთელობის დაცვა|health care|medical|health tech",
    "pharma": "ფარმაცია|ფარმაცევტიკა|ფარმაცევტული სექტორი|pharmaceutical|pharmaceuticals",
    "medtech": "medical technology",
    "education": "განათლება|საგანმანათლებლო სექტორი|უმაღლესი განათლება|higher education|edtech",
    "construction": "მშენებლობა|სამშენებლო სექტორი|სამშენებლო სფერო",
    "real estate": "უძრავი ქონება|უძრავი ქონების განვითარება|property development|real estate development|proptech",
    "manufacturing": "წარმოება|მრეწველობა|ინდუსტრიული წარმოება|industrial production",
    "travel": "ტურიზმი|მოგზაურობა|tourism|travel and tourism",
    "hospitality": "სასტუმრო ბიზნესი|სასტუმროები|სასტუმრო მომსახურება|hotels",
    "food service": "რესტორნები|საზოგადოებრივი კვება|restaurants|food services",
    "food and beverage": "საკვები და სასმელი|კვების მრეწველობა|food & beverage",
    "logistics": "ლოგისტიკა|ტრანსპორტი და ლოგისტიკა|გადაზიდვები|transportation and logistics",
    "automotive": "ავტომობილები|ავტოინდუსტრია|საავტომობილო ინდუსტრია|automobile",
    "energy": "ენერგეტიკა|ენერგია|utilities",
    "gaming": "სათამაშო ბიზნესი|აზარტული თამაშები|gambling",
    "agriculture": "სოფლის მეურნეობა|აგრობიზნესი",
    "nonprofit": "არასამთავრობო სექტორი|არასამთავრობო ორგანიზაცია|ngo|non-profit",
    "media": "მედია|მასმედია",
    "design": "დიზაინი|ui/ux", "hr": "ადამიანური რესურსები|human resources",
    "sales": "გაყიდვები", "marketing": "მარკეტინგი", "consulting": "კონსალტინგი",
    "customer service": "მომხმარებელთა მომსახურება",
}
ALIASES = {alias: tag for tag, variants in _GROUPS.items() for alias in [tag, *variants.split("|")]}
UNKNOWN = {"", "-", "—", "unknown", "other", "none", "n/a", "null", "სხვა", "უცნობი", "არ არის მითითებული"}


def canonical(tag):
    key = " ".join(tag.casefold().split()) if isinstance(tag, str) else ""
    return "" if key in UNKNOWN else ALIASES.get(key, key)


def company_key(name):
    words = re.findall(r"\w+", (name or "").casefold())
    forms = {"შპს", "სს", "llc", "inc", "plc", "ltd", "jsc", "gmbh"}
    while words and words[0] in forms:
        words.pop(0)
    while words and words[-1] in forms:
        words.pop()
    return " ".join(words)


# Exact names only. For example, a bank and its insurer have distinct sectors.
_COMPANIES = {
    "banking": "თიბისი|თიბისი ბანკი|tbc bank|tbc|ლიბერთი, ბაზისბანკ ჯგუფი|ლიბერთი ბანკი|ლიბერთი|liberty bank|ბაზისბანკი|basisbank|კრედო ბანკი|credo bank|საქართველოს ბანკი|bank of georgia|პროკრედიტ ბანკი|procredit bank|hash bank|მიკრობანკი კრისტალი|ტერაბანკი|terabank|ქართუ ბანკი",
    "insurance": "თიბისი დაზღვევა|tbc insurance|ალდაგი|aldagi|ჯიპიაი ჰოლდინგი|gpi holding|იმედი ლ",
    "technology": "Supabase|სითიქომი|F1 - კომპიუტერული სერვისი|TNET|EPAM Georgia|Exactpro Georgia",
    "telecom": "სილქნეტი|silknet|მაგთიკომი|magticom|სელფი მობაილ|cellfie mobile|სქაიტელი|skytel",
    "energy": "თბილისი ენერჯი|tbilisi energy|თელასი|ენერგო პრო ჯორჯია",
    "retail": "ნიკორა ტრეიდი|ნიკორა სუპერმარკეტი|აგროჰაბი|agrohub|ბიბლუსი|Carrefour Georgia|კარფური|გუდვილი|LC Waikiki|პეპელა|ბიომარკეტი|SPAR Georgia|სპარ საქართველო|სუპერმარკეტების ქსელი მაგნიტი|ზღაპარი|AFG Retail Georgia (Cenomi)|ალტა|ზუმერი|Zoommer",
    "healthcare": "ჯერარსი|ამერიკული ჰოსპიტალი თბილისი|ახალი ჯანმრთელობის და ესთეტიკის ცენტრი|ავერსის კლინიკა|ევექსი|ევექსის კლინიკები|ვისტამედი",
    "pharma": "PSP ფარმა|პსპ ფარმა|ავერსი ფარმა|ჯიპისი|ფარმადეპო",
    "real estate": "არქი|archi|Sakura Properties|m2 უძრავი ქონება",
    "construction": "სამშენებლო კომპანია ანაგი|ანაგი",
    "manufacturing": "ჰანიველ ცემენტი|ჰაიდელბერგცემენტ ჯორჯია",
    "automotive": "ამბოლი|Indigo Cars|კავკასიის ავტოიმპორტი|თეგეტა მოტორსი|Tegeta Motors|CarMate",
    "logistics": "საქართველოს ფოსტა|georgian post|Inex Group|United Transport|ინექს ჯგუფი",
    "nonprofit": "ჩერნოვეცკის ფონდი",
    "food service": "ვენდის|KFC|ანტრე|მაკდონალდსი|McDonalds Georgia",
    "food and beverage": "PepsiCo|კოკა კოლა ბოთლერს ჯორჯია",
    "gaming": "BET25|აჭარაბეთი|adjarabet",
}
COMPANIES = {company_key(name): tag for tag, names in _COMPANIES.items() for name in names.split("|")}


def company_industry(name):
    return COMPANIES.get(company_key(name))
