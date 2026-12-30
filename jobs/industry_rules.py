"""High specificity Georgian and English industry clues. Never infer from employee benefits."""
import re

from .industry_catalog import company_key

_ORG = {
    "banking": r"ბანკი|მიკრობანკი|bank|საბანკო სექტორ\w*",
    "insurance": r"სადაზღვევო (?:კომპანია|ბროკერი)|insurance (?:company|group)",
    "healthcare": r"კლინიკა|კლინიკათა ქსელი|ჰოსპიტალი|საავადმყოფო|სამედიცინო ცენტრი|სტომატოლოგიური კლინიკა|hospital|clinic|medical center",
    "pharma": r"სააფთიაქო ქსელი|აფთიაქი|ფარმაცევტული კომპანია|pharmaceutical company|pharmacy chain",
    "education": r"უნივერსიტეტი|სკოლა|საბავშვო ბაღი|კოლეჯი|სასწავლო ცენტრი|university|school|college",
    "hospitality": r"სასტუმრო|სასტუმროების ქსელი|hotel|resort",
    "travel": r"ტურისტული (?:კომპანია|სააგენტო)|ტუროპერატორი|tour operator|travel agency",
    "construction": r"სამშენებლო კომპანია|construction company",
    "real estate": r"უძრავი ქონების (?:სააგენტო|კომპანია)|დეველოპერული კომპანია|real estate (?:agency|development company|developer)",
    "retail": r"სუპერმარკეტი|ჰიპერმარკეტი|სუპერმარკეტების ქსელი|მაღაზიათა ქსელი|მაღაზიების ქსელი|supermarket|retail chain",
    "automotive": r"ავტოსერვისი|ავტოცენტრი|ავტოსალონი|car dealership",
    "logistics": r"ლოგისტიკური კომპანია|სატრანსპორტო კომპანია|საკურიერო კომპანია|logistics company|freight forwarder",
    "food service": r"რესტორანი|კაფე|რესტორნების ქსელი|სწრაფი კვების ქსელი|restaurant|cafe",
    "technology": r"ტექნოლოგიური კომპანია|პროგრამული უზრუნველყოფის კომპანია|software (?:development )?company|technology company|software studio",
    "manufacturing": r"ქარხანა|საწარმოო კომპანია|საწარმო(?! დანადგარ)|manufacturing company",
    "telecom": r"სატელეკომუნიკაციო კომპანია|ინტერნეტ პროვაიდერი|internet service provider",
    "nonprofit": r"არასამთავრობო ორგანიზაცია|საქველმოქმედო ფონდი|charitable foundation",
}
_SECTOR = {
    "banking": r"ბანკის ფილიალ\w*|საბანკო (?:სექტორ|პროდუქტ|ოპერაცი|მომსახურებ)\w*|საკრედიტო ოფიც\w*",
    "insurance": r"სადაზღვევო (?:პროდუქტ|აგენტ|კომპანი|პოლის)\w*|დაზღვევის (?:აგენტ|გაყიდვ)\w*",
    "healthcare": r"(?:სტომატოლოგი|ექიმი|ექთანი|კლინიკის|კლინიკაში|ჰოსპიტლის|საავადმყოფოს|სამედიცინო ცენტრის|პაციენტთა მომსახურების)",
    "pharma": r"ფარმაცევტ\w*|აფთიაქ\w*|სააფთიაქო ქსელ\w*",
    "retail": r"სუპერმარკეტ\w*|საცალო ვაჭრობ\w*|მაღაზიის|მაღაზიაში|მაღაზიათა ქსელ\w*",
    "education": r"მასწავლებ\w*|უნივერსიტეტ\w*|სკოლაში|სკოლის|ლექტორი|საბავშვო ბაღ\w*",
    "travel": r"ტურიზმ\w*|ტუროპერატორ\w*|ტურისტული (?:კომპანი|სააგენტო)\w*|tourism",
    "hospitality": r"სასტუმრო\w*|hotel (?:manager|receptionist)|housekeeping",
    "food service": r"რესტორან\w*|კაფეში|მიმტან\w*|ბარისტა|ბარმენი|სწრაფი კვების ობიექტ\w*|შეფ მზარეულ\w*",
    "real estate": r"უძრავი ქონებ\w*|real estate",
    "construction": r"მშენებლობ\w*|სამშენებლო (?:ობიექტ|სექტორ|კომპანი|სამუშაო)\w*|construction site",
    "manufacturing": r"ქარხან\w*|საწარმოო ხაზ\w*|წარმოებაში|საწარმოში|წარმოების ოპერატორ\w*",
    "logistics": r"ლოგისტიკ\w*|საერთაშორისო გადაზიდვ\w*|freight forwarding",
    "automotive": r"ავტონაწილ\w*|ავტომობილების (?:გაყიდვ|იმპორტ)\w*|ავტოსერვის\w*|ავტომექანიკოს\w*",
    "telecom": r"ტელეკომუნიკაცი\w*|ინტერნეტ პროვაიდერ\w*",
    "e-commerce": r"ელექტრონული კომერცი\w*|ონლაინ მაღაზი\w*",
    "agriculture": r"აგრონომ\w*|მეფრინველეობ\w*|სოფლის მეურნეობ\w*",
}


def compile_rules(rules):
    return {tag: re.compile(r"\b(?:" + value + r")\b") for tag, value in rules.items()}


ORGS = compile_rules(_ORG)
SECTORS = compile_rules(_SECTOR)
# Cut off requirements, benefits and contact sections. A reference to another
# sector in a list of accepted qualifications is not employer evidence.
_STOP = re.compile(r"\b(?:მოთხოვნები|საკვალიფიკაციო|კვალიფიკაცია|გთავაზობთ|ბენეფიტები|"
                   r"requirements|qualifications|benefits|what we offer|apply now)\b")


def unique_sector(rules, text):
    hits = [tag for tag, pattern in rules.items() if pattern.search(text)]
    return hits[0] if len(hits) == 1 else None


def industry_clue(company, title, description):
    org = unique_sector(ORGS, company_key(company))
    if org:
        return org, "company_name"
    text = " ".join((description or "")[:1800].casefold().split())
    intro = _STOP.split(text, maxsplit=1)[0][:600]
    name = unique_sector(ORGS, intro)
    if name:
        return name, "description"
    title_tag = unique_sector(SECTORS, company_key(title))
    if title_tag:
        return title_tag, "title_fallback"
    # Restrict weaker inflected phrases to a single consistent sector.
    matches = [(key, list(pattern.finditer(intro))) for key, pattern in SECTORS.items()]
    hits = [(key, items) for key, items in matches if items]
    if len(hits) == 1:
        tag, items = hits[0]
        if len(items) >= 2 or (items[0].start() < 100 and tag not in {"insurance", "banking"}):
            return tag, "description_hint"
    return "", "unknown"


def shareable(name):
    key = company_key(name)
    if len(key) < 3 or key in {"კომპანია", "დამსაქმებელი", "ორგანიზაცია", "კერძო კომპანია", "ვაკანსია",
                               "unknown", "company", "confidential", "hr ge", "hrge", "hrra", "jobs ge", "myjobs ge"}:
        return False
    return not re.search(r"recruit|დასაქმების სააგენტო|რეკრუტ|staffing|anonymous|კონფიდენციალ", key)
