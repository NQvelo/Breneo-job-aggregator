"""High specificity Georgian and English industry clues. Never infer from employee benefits."""
import re

from .industry_catalog import company_industry, company_key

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


def shareable(name):
    key = company_key(name)
    if len(key) < 3 or key in {"კომპანია", "დამსაქმებელი", "ორგანიზაცია", "კერძო კომპანია", "ვაკანსია",
                               "unknown", "company", "confidential", "hr ge", "hrge", "hrra", "jobs ge", "myjobs ge"}:
        return False
    return not re.search(r"one point|bound solutions|expansion international group limited|recruit|დასაქმების სააგენტო|რეკრუტ|staffing|anonymous|კონფიდენციალ", key)


# Specific employer identities and self-descriptions. Unlike broad keywords,
# these describe what the business does. Never propagate text clues to peers.
_BUSINESS = compile_rules({
    "education": r"აცხადებს .{2,60} სასწავლო კურსზე მიღებას",
    "research": r"სამეცნიერო[- ]კვლევითი ინსტიტუტი",
    "entertainment": r"კარაოკე კაბინების ქსელ\w*",
    "saas": r"saas (?:\(software as a service\) )?(?:სტარტაპი|startup|company)",
    "language services": r"interpreting and language services provider|translation agency",
    "engineering": r"საინჟინრო, საპროექტო და სამშენებლო მენეჯმენტის კომპანია|სპეციალიზირებულია საინჟინრო სისტემების პროექტირებ\w*|ოპერირებს mep \(.{1,70}\) საინჟინრო სფეროში",
    "e-commerce": r"წარმოადგენს (?:უმსხვილეს )?ონლაინ მოლს",
    "energy": r"მზის ენერგიის კომპანია|ელექტროენერგიის მიმწოდებელი კომპანია",
    "accounting": r"ბუღალტრულ[- ]ფინანსური აუთსორსინგის კომპანია|accounting firm",
    "legal services": r"იურიდიული ჯგუფი|იურიდიული ფირმა|international law firm",
    "customer service": r"support-as-a-service (?:leader|provider)",
    "fintech": r"technology-driven financial company|fintech company",
    "real estate": r"აპარტამენტების კომპლექსი|საცხოვრებელი კომპლექსი",
    "agriculture": r"ბოსტნეულის მწარმოებელ\w*|აგრარული სექტორის ლიდერი კომპანიაა|ცხოველთა საკვების წარმოება",
    "distribution": r"სადისტრიბუციო კომპანი(?:ა|აა|ას|აში)|სადისტრიბუციო და სავაჭრო კომპანია|"
                    r"ოფიციალური დისტრიბუტორი|ექსკლუზიური დისტრიბუტორი|იმპორტი და დისტრიბუცია|"
                    r"იმპორტსა და დისტრიბუცია\w*|it distribution business",
    "lending": r"(?:მიკროსაფინანსო|საკრედიტო|სალიზინგო) (?:ორგანიზაცია|კომპანია|დაწესებულება)\w*|"
               r"სთავაზობს სხვადასხვა ტიპის საკრედიტო პროდუქტებს|გასცემს (?:ყველა ტიპის )?სალომბარდე სესხს|leasing company",
    "financial institution": r"(?:საფინანსო|ფინანსური) (?:ორგანიზაცია|კომპანია|კორპორაცია)(?:ა|ს|ში)?|"
                          r"სასესხო ვალდებულებების მართვის სფერო\w*",
    "healthcare": r"healthcare intelligence and clinical research organi[sz]ation|სამედიცინო ლაბორატორი\w*|კლინიკური ონკოლოგიის ინსტიტუტი|"
                  r"ამბულატორიული ცენტრისთვის|კლინიკების ქსელი|ჰოსპიტალური ქსელი|"
                  r"ესთეტიკური მედიცინის ცენტრი|ბავშვთა რეაბილიტაციისა და აბილიტაციის ცენტრი",
    "pharma": r"ბიოფარმაცევტული კომპანია\w*|ფარმაცევტული წარმოების კომპანია\w*",
    "medtech": r"სამედიცინო (?:სახარჯი მასალებისა და აპარატურის|პროდუქციის) (?:იმპორტი|იმპორტიორი|დისტრიბუცია\w*)|"
               r"ლაბორატორიული აღჭურვილობისა და ჯანდაცვის სფეროში|medical device manufacturer",
    "automotive": r"ავტოიმპორტიორი კომპანია|ავტომობილების სადილერო კომპანია|ავტოგაქირავების ბრენდი|"
                  r"ავტომობილების (?:ოფიციალური დილერი|იმპორტიორი)|ავტოიმპორტის კომპანია",
    "logistics": r"ლოჯისტიკურ(?:ი კომპანია\w*| ბაზარზე)|ლოგისტიკური კომპანიაა|shipping company|"
                 r"საერთაშორისო გადაზიდვების განხორციელება|freight forwarding company",
    "hospitality": r"კომპანიას სტუმარ-მასპინძლობის სფეროში|სასტუმრო კომპლექსი|აპარტ[- ]?სასტუმრო|სასტუმროთა ქსელი|ბუტიკ სასტუმრო",
    "food service": r"კაფეტერიების ქსელი|საცხობების ქსელი|რესტორნების ქსელი|ჯანსაღი კვების (?:კომპანია|კონცეფციის ბარი)",
    "food and beverage": r"სასმელების (?:მწარმოებელ\w*|კომპანია)|საკონდიტრო კომპანია\w*|"
                         r"საკვები პროდუქტების წარმოების, ლოჯისტიკისა და დისტრიბუციის|ფქვილის მწარმოებელი|ღვინის მწარმოებელი",
    "gaming": r"ონლაინ სამორინე|casino operator|we are an international igaming product",
    "retail": r"ტექნიკის მაღაზია|ბრენდული მარკეტით|ტექნიკის ქსელი|აქსესუარების მაღაზია|"
              r"ჰიპერმარკეტების ქსელი|მარკეტების ქსელი|სამედიცინო პროდუქციის მაღაზიათა ქსელს|"
              r"მაღაზიების საცალო ქსელი|აერთიანებს ქსელურ მაღაზიებს|წარმოადგენს სუპერმარკეტების ქსელს|"
              r"მარკეტის[„“\"]? ქსელს|fashion showroom|საცალო[- ]?საბითუმო რეალიზაცია\w*|ჰიპერმარკეტია|ტექნიკის შოურუმი\w*",
    "manufacturing": r"მუყაოს (?:ყველაზე მსხვილი )?მწარმოებელია|ავეჯის წარმოების კომპანია|შესაფუთი მასალების მწარმოებელი|"
                     r"საწარმოო ხაზების მწარმოებელი|აწარმოებს ჩამდინარე წყლების გამწმენდ სისტემებს",
    "technology": r"it (?:კომპანიაა|ინტეგრატორი)|ტექნოლოგიური კომპანიაა|software development studio",
    "travel": r"ტურისტულ კომპანია\w*|ტურისტული კომპანიაა",
    "construction": r"სამშენებლო და სარემონტო კომპანია\w*|საგზაო[- ]სამშენებლო კომპანია\w*|"
                    r"სამშენებლო ბაზრის ერთ-ერთ კონკურენტულ ფიგურად იქცა|ინდუსტრია: სამშენებლო-დეველოპერული|სამშენებლო[- ]დეველოპერული კომპანია\w*|სამშენებლო და დეველოპური კომპანია",
    "consulting": r"საკონსულტაციო კომპანია\w*|consulting firm|audit, tax and consulting firms",
    "fitness": r"ფიტნეს (?:კლუბი|დარბაზი|სივრცე)|სპორტული დარბაზი|fitness club",
    "beauty": r"სილამაზის (?:სალონი|სალონთა ქსელი)|ესთეტიკური ცენტრი|beauty salon",
    "security services": r"დაცვის კომპანია|დაცვის სამსახურის კომპანია|private security company",
    "advertising": r"სარეკლამო კომპანია\w*|სარეკლამო სააგენტო",
    "fire safety": r"სახანძრო უსაფრთხოების კომპანია",
    "sports": r"საფეხბურთო კლუბი|football club",
    "transportation": r"ტაქსოპარკი|სამგზავრო გადაყვანის კომპანია",
    "water supply": r"წყალმომარაგების კომპანია\w*",
    "insurance": r"სადაზღვევო ჯგუფი|სადაზღვევო კომპანიაა",
})
_NAME_ONLY = compile_rules({
    "retail": r"მაღაზია|ავეჯის შოურუმი|duty free|cash (?:and )?carry",
    "food service": r"ბისტრო|კაფეტერია",
    "food and beverage": r"საკონდიტრო|მეღვინეობა|ლუდის კომპანია",
    "gaming": r"სამორინე|კაზინო|სლოტ კლუბი",
    "healthcare": r"დენტალი|სტომატოლოგია|კლინიკები",
    "beauty": r"ესთეტიკის ცენტრი|beauty salon",
    "fitness": r"fitness|gym",
    "education": r"აკადემია|სასწავლო ინსტიტუტი",
    "hospitality": r"კურორტი|hotels",
    "arts and culture": r"მუზეუმების გაერთიანება|მუსიკალური ჯგუფი",
    "automotive": r"ავტო იმპორტი|rent a car",
    "logistics": r"shipping",
    "lending": r"ლიზინგი|მიკროსაფინანსო ორგანიზაცია",
})
_CORE_ROLE = compile_rules({
    "real estate": r"საცხოვრებელი კომპლექსის მენეჯერი|ვილების გაყიდვების მენეჯერი",
    "logistics": r"სტივიდორი",
    "construction": r"სამშენებლო პროექტების მართვის დირექტორი",
    "retail": r"საცალო ქსელის მენეჯერი|მაღაზია \w+ ის დამხვედრი",
    "healthcare": r"შინაგანი მედიცინის სპეციალისტი|aba თერაპევტი|ექთნის თანაშემწე|რადიოლოგი|სტომატოლოგის ასისტენტი|ექიმის ასისტენტი",
    "banking": r"საბანკო მოლარე|საბანკო ოპერატორი",
    "food service": r"რესტორნისა და სერვისის მენეჯერი|რესტორნის (?:სერვისის |დარბაზის )?მენეჯერი",
    "gaming": r"ონლაინ თამაშის წამყვანი|კრუპიე",
})
_BOUNDARY = re.compile(r"\b(?:მოთხოვნ\w*|საკვალიფიკაციო|კვალიფიკაცი\w*|აუცილებელი|უნარები|გამოცდილება|"
                       r"მოვალეობ\w*|ფუნქციები|პასუხისმგებლობ\w*|სამუშაო პირობები|ანაზღაურება|"
                       r"ბენეფიტ\w*|benefits|qualifications|responsibilities|requirements|perks|we offer)\b")
_INCIDENTAL = re.compile(r"\b(?:გამოცდილებ\w*|კლიენტებ\w*|მომხმარებლებ\w*|პარტნიორები|შორისაა|"
                         r"თანამშრომლობს|მომსახურებას უწევს|წარსულში|თავდაპირველად|პირველი ნაბიჯები|ყოფილი|"
                         r"არ არის|არ ვართ|არ წარმოადგენს|not (?:a|an)|experience|clients?|customers?|working with|selling to|previously|formerly|used to be)\b")


def industry_clue(company, title, description):
    """Use one consistent, affirmative sector. Never score by keyword frequency."""
    name = company_key(company)
    text = " ".join((description or "")[:1800].casefold().split())
    intro = _BOUNDARY.split(text, maxsplit=1)[0][:550]
    # Some templates put the employer section after schedule or compensation.
    about = re.search(r"\b(?:კომპანიის შესახებ|about the company)\b", text)
    if about and about.start() >= len(intro):
        section = _BOUNDARY.split(text[about.end():], maxsplit=1)[0][:450]
        intro += " " + section
    # Stop at incidental references before searching the older, broader vocabulary.
    overview = _INCIDENTAL.split(_STOP.split(intro, maxsplit=1)[0], maxsplit=1)[0]
    evidence = {}
    # Publishers sometimes identify the actual employer in the opening line.
    # Require an explicit hiring statement, never a brand elsewhere in the ad.
    hiring = re.match(
        r"(?:კომპანია )?(.{2,64}?) (?:აცხადებს ვაკანსიას|is pleased to announce a vacancy|is looking for)\b",
        intro,
    )
    if hiring and (not shareable(company) or intro.startswith("კომპანია ")):
        employer = company_industry(hiring[1])
        if employer:
            evidence[employer] = "business_text"
    if re.match(r'^(?:კომპანია )?მარკეტი [„"«]', intro):
        evidence["retail"] = "business_text"
    if re.search(r"ერთ-ერთ წამყვან ბანკში გთავაზობთ დასაქმების შესაძლებლობას", intro):
        evidence["banking"] = "business_text"
    for source, patterns, value in (
        ("company_name", ORGS, name),
        ("business_name", _NAME_ONLY, name),
        ("business_name", _BUSINESS, name),
        ("description", ORGS, overview),
        ("business_text", _BUSINESS, intro),
        ("specialist_title", _CORE_ROLE, company_key(title)),
    ):
        for tag, pattern in patterns.items():
            match = pattern.search(value)
            if not match:
                continue
            if source == "business_text":
                prefix = value[:match.start()]
                # A named recruiting client is the employer for this posting.
                if _INCIDENTAL.search(prefix) and not re.search(r"partnering with our client, a (?:healthcare )?$", prefix):
                    continue
                if tag == "consulting" and re.search(r"\bhr საკონსულტაციო", value):
                    continue
            evidence.setdefault(tag, source)
    if "lending" in evidence:
        evidence.pop("financial institution", None)
    if len(evidence) > 1:
        return "", "unknown"
    if evidence:
        return next(iter(evidence.items()))

    # Weaker clues require a single sector, with repetition or an early mention.
    title_key = company_key(title)
    sectors = [tag for tag, pattern in SECTORS.items() if pattern.search(title_key)]
    if len(sectors) == 1:
        return sectors[0], "title_fallback"
    matches = [(tag, list(pattern.finditer(overview))) for tag, pattern in SECTORS.items()]
    hits = [(tag, items) for tag, items in matches if items]
    if len(hits) == 1:
        tag, items = hits[0]
        if len(items) >= 2 or (items[0].start() < 100 and tag not in {"insurance", "banking"}):
            return tag, "description_hint"
    return "", "unknown"
