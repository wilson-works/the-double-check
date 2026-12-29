from __future__ import annotations

import re
from typing import Final

_ANY_TOKEN: Final = re.compile(r"\[[A-Z][A-Z0-9 -]*\]")

_STOP: Final = frozenset(
    "on ref reference conf confirmation id trn trace memo for via acct account accts xxxx ending web ppd ccd des indn "
    "co tel sent received rcvd payment pmt transfer xfer deposit dep from to at the of and inv invoice no num number "
    "date dated amt amount check chk total due pd paid fee fees tax taxes ach debit credit card online mobile app "
    "pending posted bal balance re regarding about per tomorrow today".split())
_ACCOUNT: Final = frozenset(
    "savings saving sav sv checking chk chking chkg mma money market brokerage ira roth hsa loan heloc line credit "
    "card visa mastercard amex share shares escrow reserve operating payroll business personal everyday way2save "
    "acct account accounts self own owner owners my".split())
BUSINESS: Final = frozenset(
    "llc inc incorporated corp corporation co company ltd lp llp pllc pc pa plc group grp holdings enterprises "
    "associates assoc partners bank banking church school ministries ministry baptist methodist catholic lutheran "
    "presbyterian chapel temple community foundation fund trust university college academy institute hospital clinic "
    "medical dental dentistry orthodontics pharmacy drug drugs health healthcare care insurance ins agency realty "
    "realtors properties property homes home construction builders building contractors landscaping lawn services "
    "service svc svcs solutions consulting consultants law firm office offices studio studios salon spa fitness gym "
    "club hotel inn motel suites airlines airline air travel tours tickets theater theatre cinema cinemas floral "
    "flowers florist farm farms ranch feed pets pet vet veterinary animal store stores shop shoppe shops market "
    "markets mart supermarket grocery groceries foods food oil gas fuel station restaurant restaurants grill grille "
    "cafe coffee bar pub tavern kitchen bakery pizza pizzeria steak steakhouse house burger burgers tacos taco diner "
    "deli bbq barbecue wings auto autos parts motors motor tire tires repair plumbing roofing electric electrical "
    "heating cooling hvac supply supplies hardware lumber depot center centre outlet warehouse wholesale distributors "
    "distribution mall plaza galleria cleaners cleaning laundry printing print signs media marketing design creative "
    "software systems tech technologies technology labs laboratories industries manufacturing mfg products equipment "
    "tools machine machinery works brewing brewery winery wines wine liquor liquors spirits beverage beverages "
    "shipping freight logistics trucking transport moving storage rental rentals leasing lease mortgage loans "
    "financial capital credit union wireless mobile telecom cable internet energy power water utility utilities city "
    "county state dept department district authority commission treasury irs usps ups fedex parking toll tolls "
    "garage dealership sales boutique jewelers jewelry optical vision eye eyecare chiropractic therapy rehab "
    "counseling learning daycare preschool nursery cafeteria catering events productions entertainment sports "
    "athletic athletics golf country gallery museum zoo park parks library post postal express transit rail "
    "garden gardens paint paints factory roadhouse chicken subs sandwiches bagels donuts doughnuts creamery cream "
    "smokehouse cantina taqueria tea juice smoothie yogurt dress dresses fabric fabrics crafts craft books bookstore "
    "music guitar cycles bikes bike outdoors outfitters sporting goods nails hair barber barbershop tanning cuts "
    "salons bistro brasserie trattoria kitchens eatery tavern saloon lounge wash detailing towing glass flooring "
    "carpet cabinets granite pools pool locksmith pest exterminating movers painting".split())
FORM_WORDS: Final = frozenset(
    "acknowledgement acknowledgment preparer preparers return returns revenue ptin itin carryforward "
    "unemployment".split())
FORM_PHRASES: Final = (
    "adjusted gross income", "gross income", "filing status single", "filing status", "married filing jointly",
    "married filing separately", "head of household", "qualifying surviving spouse", "general information",
    "presidential election campaign",
)

def _phrase_pat(p: str) -> str:
    out = ""
    for i, w in enumerate(p.split()):
        out += ("" if i == 0 else "(?::? )" if p.split()[i - 1] == "status" else " ") + re.escape(w)
    return out


FORM_PHRASE: Final = re.compile(r"(?<![a-z0-9'-])(?:" + "|".join(
    _phrase_pat(p) for p in sorted(FORM_PHRASES, key=len, reverse=True)) + r")(?![a-z0-9'-])")
ROLE_WORDS: Final = (
    "clerk", "agent", "officer", "manager", "teller", "rep", "representative", "attendant", "examiner", "adjuster",
    "assistant", "technician", "deputy", "sergeant", "inspector", "notary",
)
ROLE_NAME: Final = re.compile(r"(?<![A-Za-z0-9])(?i:" + "|".join(ROLE_WORDS) + r")\.?"
                              r"(?:[ \t]*[:,][ \t]+|[ \t]+-[ \t]+|[ \t]+)([A-Z][A-Za-z'\-]*)(?![A-Za-z0-9])")
COMMON: Final = BUSINESS | FORM_WORDS | frozenset(
    "a an the and or but if then else of in on at to for from by with without about above below over under into onto "
    "is are was were be been being am do does did done have has had having will would shall should can could may "
    "might must i you he she it we they me him her us them my your his its our their this that these those here "
    "there what which who whom whose when where why how all any both each few more most other some such no nor not "
    "only own same so than too very just also please thanks thank regards dear hello hi best sincerely yours call "
    "called email emailed send sent see saw meet met ask asked review reviewed sign signed attached attach invoice "
    "statement report summary note notes memo letter re subject date total amount balance due paid pay payment "
    "payments account accounts number page section schedule form forms line lines item items detail details period "
    "year month week day today tomorrow yesterday new old next last first second third final draft copy original "
    "january february march april may june july august september october november december monday tuesday "
    "wednesday thursday friday saturday sunday jan feb mar apr jun jul aug sep sept oct nov dec mon tue wed thu fri "
    "sat sun mr mrs ms miss dr sir madam team staff client clients customer customers vendor vendors employee "
    "employees contractor contractors owner owners member members partner partners shareholder shareholders spouse "
    "dependent dependents name names address phone fax website north south east west street st road rd avenue ave "
    "drive dr lane ln court ct suite ste apt unit box po united states america american texas texan federal "
    "national international usa us tx questions question thank call let know get got make made take took give gave "
    "keep kept go went come came look looked find found tell told work worked working use used need needed want "
    "wanted like liked help helped start started stop end ended order ordered ship shipped deliver delivered "
    "receive received confirm confirmed approve approved discuss discussed lunch dinner breakfast meeting coffee "
    "budget budgets plan plans tomorrow tonight morning afternoon evening register journal ledger roster list listing "
    "wages wage tips other compensation withheld withholding income employer employers employee's identification "
    "control local box boxes nonemployee rents royalties gross net hours hour rate rates regular overtime ot bonus "
    "commission commissions deductions deduction ytd current earnings fed fit sit oasdi med ss medicare retirement "
    "vision life social security allocated dependent care nonqualified plans statutory third party sick leave "
    "distributive share ordinary business rental real estate guaranteed payments section deductions credits "
    "beginning ending capital contributed withdrawals distributions shareholder's partner's percentage ownership "
    "profit loss stock recipient's payer's payer tin federal state city zip code".split())
_FIRST_NOT: Final = frozenset(
    "will bill mark may june april august art guy rich chance hope joy faith sunny dawn rod cliff glen dale lane "
    "price penny candy holly ivy max jack chase royal king prince major sterling summer autumn winter star sky "
    "rose lily daisy iris ruby pearl crystal amber jade misty storm river rocky hunter carter cash sale gale "
    "page bob don del van von la le de du al an ben will ray sky golden berry".split())
_TITLE: Final = re.compile(r"^(?:mr|mrs|ms|miss|mx|dr|prof)\.?$")
_SUFFIX: Final = frozenset("jr sr ii iii iv md cpa esq phd dds".split())


PARTICLES: Final = frozenset("st ste saint de la del della van der den von mc mac o di da le du bin ibn al el ten ter "
                             "dos das".split())
_KEY_NOISE: Final = frozenset("ttee trustee trust estate of dba the and".split())


_SHOP_WORDS: Final = frozenset(
    "payroll fee fees ride rides event events trip trips main mutual dairy queen lobby hobby barrel cracker lobster "
    "theatres theaters express quick big great grand royal golden silver gold blue red green black white little "
    "lone star sun moon north south east west central metro city county valley ridge creek river lake bay hills "
    "mountain canyon prairie plains coast island pacific atlantic eagle falcon hawk bear wolf fox lion tiger "
    "pizza burger taco tacos donut bagel wings grill deli cafe bistro diner kitchen house home depot mart market "
    "store shop shoppe outlet club works world planet nation national america american texas usa united global "
    "first second third one two three four five ten hundred thousand prime premier elite pro plus max mega super "
    "smart easy fast fresh pure natural organic green clean bright happy lucky magic wonder dream dollar penny "
    "cash credit pay payments mobile digital online net web cloud data tech soft".split())


_NOT_NAME: Final = frozenset(
    "the and of for to from with in on at by a an or re per via dba aka fbo inc llc co corp ltd lp llp pllc pc pa "
    "zelle venmo paypal payroll transfer xfer wire split paid pay payment pmt reimb reimbursement refund ach p2p "
    "cash app check chk deposit dep direct debit credit online mobile bank card pos purchase memo note conf ref "
    "please call called thanks thank dear attn attention hello hi lunch dinner meeting met coffee tenant tenants "
    "our your their my his her its we you they he she it is was be has have had will would can could may might "
    "about after before this that these those here there today tomorrow yesterday sent received from invoice "
    "employee employer spouse dependent member partner shareholder owner recipient contractor vendor customer ein "
    "total balance amount date name address phone email page register report statement summary "
    "january february march april may june july august september october november december jan feb mar apr jun jul "
    "aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday".split())
_TITLES: Final = frozenset("mr mrs ms miss mx dr prof".split())
_GROUP_WORDS: Final = frozenset("transfer epayment payment autopay invoice card investments deposit fee fees".split())


BANK_SHORT: Final = frozenset(
    "mktpl mktp pmts pmt pymt pymnt payt whse subscr subscrip uverse usataxpymt purch dbt crd ppd ccd recur autopay "
    "onln bkg xfr xfer trnsfr trf inst intl svc svcs srvc srvcs chg chrg bal dep wdl atm pos tst paypl amzn amzn.com "
    "mktplace prch pymts reimb reimbursement dda ach web ctr dept assn ins corp intrnt wireles comm telecom ltd "
    "conf confirmation ref trace indn des adv cust util utils utl elec mtg mtge hoa svc".split())
_STATE_WORDS: Final = frozenset(
    "al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or pa "
    "ri sc sd tn tx ut vt va wa wv wi wy dc alabama alaska arizona arkansas california colorado connecticut delaware "
    "florida georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts "
    "michigan minnesota mississippi missouri montana nebraska nevada ohio oklahoma oregon pennsylvania tennessee "
    "texas utah vermont virginia washington wisconsin wyoming".split())
