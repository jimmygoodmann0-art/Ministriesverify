"""Somali version of the staff portal.

Staff pick the language with the small English | Soomaali switch at the bottom right of every portal page (it is
remembered in a cookie). Instead of editing every template, exact pieces of screen text are swapped for their Somali
version just before the page is sent. Anything not listed below simply stays in English, so a missing line never
breaks a page. To translate more, add the exact English text and its Somali version to SO.
"""
import re

SO = {
    # navigation
    "Registry": "Diiwaanka", "Dashboard": "Bogga Hore", "Documents": "Dukumeentiyada",
    "Issue document": "Bixi dukumeenti", "+ Issue new document": "+ Bixi dukumeenti cusub",
    "Register old paper": "Diiwaangeli warqad hore", "Online applications": "Codsiyada online",
    "Insight": "Aragti", "Analytics": "Falanqayn", "Registry statistics": "Tirakoobka diiwaanka",
    "Expiring soon": "Dhacaya dhawaan", "Reports": "Warbixinnada", "Exports": "Soo saar xog",
    "System": "Nidaamka", "Alerts": "Digniino", "Help guide": "Hagaha", "Security": "Amniga", "Design": "Naqshad", "Health": "Caafimaadka nidaamka",
    "Ministries &amp; users": "Wasaaradaha iyo isticmaalayaasha", "Account": "Akoon", "Log out": "Ka bax",
    "Sign in": "Gal", "Staff sign in": "Gelitaanka shaqaalaha", "Username": "Magaca isticmaalaha",
    "Password": "Erayga sirta",
    "Official Government Document Verification &amp; Registry Portal":
        "Albaabka Rasmiga ah ee Hubinta iyo Diiwaangelinta Dukumeentiyada Dowladda",
    # lists and statuses
    "Filter": "Shaandhee", "Search by holder name": "Ku raadi magaca", "All statuses": "Xaaladaha oo dhan",
    "Awaiting approval": "Sugaya ansixin", "Valid": "Sax", "Expired": "Dhacay", "EXPIRED": "DHACAY",
    "Revoked": "La joojiyay", "Replaced": "La beddelay", "Holder": "Qofka haysta", "Type": "Nooca",
    "Ministry": "Wasaaradda", "Status": "Xaalad", "Expires": "Dhacaya", "Issued": "La bixiyay",
    "Document": "Dukumeenti", "Total": "Wadarta", "History": "Taariikhda", "Open": "Fur", "Preview": "Hordhac",
    "No documents found.": "Dukumeenti lama helin.", "None.": "Midna.", "No reports.": "Warbixin ma jirto.",
    "No applications waiting.": "Codsi sugaya ma jiro.",
    "Nothing expiring in this period.": "Wax dhacaya muddadan ma jiro.",
    "Waiting for your approval": "Sugaya ansixintaada", "Recently created": "Dhawaan la sameeyay",
    "What do you want to issue?": "Maxaad rabtaa inaad bixiso?",
    # buttons
    "Save": "Keydi", "Cancel": "Jooji", "Back": "Dib u noqo", "Next": "Xiga", "Previous": "Hore",
    "Show": "Muuji", "Accept": "Aqbal", "Reject": "Diid", "Continue": "Sii wad",
    "Download PDF": "Soo deji PDF", "Download CSV": "Soo deji CSV", "Download": "Soo deji",
    "Approve and issue": "Ansixi oo bixi", "Approve selected": "Ansixi kuwa la doortay",
    "Edit draft": "Wax ka beddel qabyada", "Delete draft": "Tirtir qabyada",
    "Reissue / renew": "Dib u bixi / cusboonaysii", "Issue duplicate copy": "Bixi nuqul labaad",
    "Revoke": "Jooji", "Revoke document": "Jooji dukumeentiga", "Save and preview PDF": "Keydi oo eeg PDF",
    "Send by WhatsApp": "Ku dir WhatsApp", "Send by SMS": "Ku dir SMS",
    "Download selected (zip)": "Soo deji kuwa la doortay (zip)",
    "Print QR stickers (A4)": "Daabac sumadaha QR (A4)", "Print card sheet (A4)": "Daabac xaashida kaararka (A4)",
    "Print certificates (A4)": "Daabac shahaadooyinka (A4)", "Print certificates (A5)": "Daabac shahaadooyinka (A5)",
    "Create renewals for selected": "U samee cusboonaysiin kuwa la doortay",
    "Record paper serial": "Diiwaangeli lambarka warqadda", "Mark as reviewed": "Calaamadee la eegay",
    # stats and headings
    "Documents issued": "Dukumeenti la bixiyay", "Public checks": "Hubinta dadweynaha",
    "Duplicate copies": "Nuqullo labaad", "Issued per month": "La bixiyay bil kasta", "By staff": "Qof kasta oo shaqaale ah",
    "Who and where": "Yaa iyo xaggee", "Top places of birth": "Goobaha dhalashada ugu badan",
    "Public checks by result": "Hubinta dadweynaha iyadoo natiijo ah", "Scan analytics": "Falanqaynta hubinta",
    "Linked records": "Diiwaannada ku xiran", "Security paper": "Warqadda amniga",
    "Tracking number": "Lambarka la socodka", "Online application:": "Codsiga online:",
    "Holder recorded as deceased": "Qofka waxaa lagu diiwaangeliyay inuu dhintay",
    "Possible duplicate:": "Laga yaabo inuu nuqul yahay:",
    "Paper serials recorded": "Lambarrada warqadaha la diiwaangeliyay",
    "Download the audit log": "Soo deji diiwaanka hubinta",
    "Sign-ins from a new device (last 30 days)": "Gelitaannada qalab cusub (30-kii maalin ee la soo dhaafay)",
    "Failed sign-ins (last 7 days), by address": "Gelitaanno fashilmay (7-dii maalin), cinwaan ahaan",
    "Show documents expiring within": "Tus dukumeentiyada dhacaya gudahood",
    "15 days": "15 maalin", "30 days": "30 maalin", "60 days": "60 maalin", "90 days": "90 maalin", "180 days": "180 maalin",
    "Two-factor login": "Galitaanka laba-xaddi", "Turn on two-factor login": "Shid galitaanka laba-xaddi",
    "Dark": "Madow", "Light": "Iftiin",
    "Applications sent by the public. Check them against the papers the applicant brings, then accept or reject. "
    "Accepted applications become normal drafts, and a different person approves them.":
        "Codsiyada ay dadku soo direen. Ku hubi warqadaha uu soo wato codsadaha, kadib aqbal ama diid. "
        "Codsiyada la aqbalo waxay noqdaan qabyo caadi ah, qof kale ayaa ansixinaya.",
}

# placeholders, titles and aria-labels use the same dictionary
SO["Reason, if rejecting (the applicant will see it)"] = "Sababta haddii la diido (codsaduhu wuu arkayaa)"
SO.update({  # menu groups, work list, search and edit pages (to be checked by a Somali speaker)
    "Daily work": "Shaqada maalinlaha", "Administration": "Maamulka", "Help and account": "Caawimo iyo akoon",
    "Printing queue": "Safka daabacaadda", "Public reports": "Warbixinnada dadweynaha", "Staff": "Shaqaalaha",
    "Organisations": "Hay'adaha", "Organisation": "Hay'adda", "Change password": "Beddel erayga sirta",
    "Public posters": "Boorarka dadweynaha", "Waiting for you": "Adiga ayay ku sugayaan",
    "Nothing is waiting for you.": "Wax ku sugaya ma jiraan.", "To approve": "In la ansixiyo",
    "Online applications to check": "Codsiyada online ee la hubinayo",
    "Certificates to print": "Shahaadooyinka la daabacayo", "Public reports to review": "Warbixinnada la eegayo",
    "Application received": "Codsi la helay", "Application rejected": "Codsi la diiday",
    "Expiring in 30 days": "Ku dhacaya 30 maalmood gudahood", "Search": "Raadi", "Clear": "Nadiifi",
    "Name, certificate number, short code or phone": "Magac, lambarka shahaadada, koodka gaaban ama taleefan",
    "More filters": "Shaandhayn dheeraad ah", "Document type": "Nooca dukumeentiga", "All": "Dhammaan",
    "Created from": "La sameeyay laga bilaabo", "Created to": "La sameeyay ilaa", "documents found": "dukumeenti la helay",
    "selected": "la doortay", "Select all on this page": "Dooro dhammaan boggan", "Print": "Daabac", "More": "Wax kale",
    "Review application": "Eeg codsiga", "Revoke this document": "Jooji dukumeentigan", "Reason": "Sababta",
    "Edit": "Wax ka beddel", "Add a staff member": "Ku dar shaqaale", "+ Add a staff member": "+ Ku dar shaqaale",
    "Add an organisation": "Ku dar hay'ad", "+ Add an organisation": "+ Ku dar hay'ad", "Name": "Magaca",
    "Roles": "Doorarka", "Role": "Doorka", "Active": "Shaqaynaya", "Switched off": "La damiyay",
    "First name": "Magaca koowaad", "Last name": "Magaca dambe", "Details": "Faahfaahin", "Create": "Samee",
    "Create account": "Samee akoon", "New password": "Eray sir ah oo cusub", "Remove": "Ka saar", "Add role": "Ku dar door",
})
SO["Serial number printed on the paper"] = "Lambarka lagu daabacay warqadda"

from .lang_more import MORE, PATTERNS  # noqa: E402

for _en, _so in MORE.items():
    SO.setdefault(_en, _so)
_PATTERNS = [(re.compile(p), so) for p, so in PATTERNS]

_TEXT = re.compile(r">([^<>]+)<")
_ATTR = re.compile(r'\b(title|placeholder|aria-label|data-confirm)="([^"]+)"')
_OPTIONAL = " (optional)"


_SEP = "\x1f"
_cache = {"at": 0.0, "data": {}}


def overrides(force=False):
    """Corrections made on the Somali review page (stored as audit-log rows, so they are backed up with the database).
    The newest row for an English text wins; an empty Somali text removes the correction."""
    import time
    if not force and time.time() - _cache["at"] < 30:
        return _cache["data"]
    data = {}
    try:
        from .models import AuditLog
        for detail in AuditLog.objects.filter(action="translation").order_by("at", "id").values_list("detail", flat=True):
            en, sep, so = detail.partition(_SEP)
            if sep:
                if so.strip():
                    data[en] = so
                else:
                    data.pop(en, None)
    except Exception:
        return _cache["data"]
    _cache["at"], _cache["data"] = time.time(), data
    return data


def save_override(user, english, somali):
    from .models import AuditLog
    AuditLog.objects.create(user=user, action="translation", detail=f"{english}{_SEP}{somali}"[:300])
    overrides(force=True)


def _swap(core):
    ov = overrides()
    core = core.replace("&#x27;", "'")  # Django writes apostrophes in labels and messages this way
    if core in ov:
        return ov[core]
    if core in SO:
        return SO[core]
    if core.endswith(_OPTIONAL) and core[:-len(_OPTIONAL)] in SO:
        return SO[core[:-len(_OPTIONAL)]] + " (ikhtiyaari)"
    for pattern, so in _PATTERNS:
        m = pattern.fullmatch(core)
        if m:
            return m.expand(so)
    return None


def to_somali(html):
    def text(m):
        raw = m.group(1)
        core = raw.strip()
        new = _swap(" ".join(core.split())) if core else None
        return m.group(0) if new is None else m.group(0).replace(core, new, 1)

    def attr(m):
        new = _swap(m.group(2))
        return m.group(0) if new is None else f'{m.group(1)}="{new}"'

    parts = re.split(r"(<script\b.*?</script>|<style\b.*?</style>)", html, flags=re.S | re.I)
    # odd items are script/style blocks and are left exactly as they are
    return "".join(p if i % 2 else _ATTR.sub(attr, _TEXT.sub(text, p)) for i, p in enumerate(parts))


SWITCH = ('<div style="position:fixed;right:10px;bottom:10px;z-index:99;background:#12306b;color:#fff;'
          'padding:5px 10px;border-radius:6px;font:12px system-ui"><a href="?plang=en" style="color:#fff">English</a>'
          ' | <a href="?plang=so" style="color:#fff">Soomaali</a></div>')


class PortalLanguageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith("/portal/"):
            return response
        choice = request.GET.get("plang")
        lang = choice if choice in ("en", "so") else request.COOKIES.get("plang", "en")
        if choice in ("en", "so"):
            response.set_cookie("plang", choice, max_age=60 * 60 * 24 * 365, samesite="Lax")
        ctype = response.get("Content-Type", "")
        if (response.status_code == 200 and ctype.startswith("text/html") and not response.streaming
                and not response.has_header("Content-Disposition")):
            html = response.content.decode(response.charset or "utf-8")
            if lang == "so":
                html = to_somali(html)
            if "</body>" in html:
                html = html.replace("</body>", SWITCH + "</body>", 1)
            response.content = html.encode(response.charset or "utf-8")
            if response.has_header("Content-Length"):
                response["Content-Length"] = str(len(response.content))
        return response
