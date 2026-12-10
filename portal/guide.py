"""Staff guide (Somali + English). Content is plain data so it can be edited without touching views."""
import io

# Each section: (title, [paragraph or ("steps", [..]) ...])
GUIDE = {
    "so": {
        "title": "Hagaha shaqaalaha: Nidaamka Xaqiijinta Dukumeentiyada",
        "intro": "Hagahan waxa loogu talagalay Bixiyaha, Ansixiyaha iyo Maamulaha. Waxa uu sharxayaa sida loo bixiyo, loo ansixiyo, loo beddelo, loona joojiyo dukumeenti.",
        "sections": [
            ("1. Doorarka", [
                ("bul", [
                    "Bixiyaha (Issuer): wuxuu geliyaa xogta dukumeentiga oo uu abuuraa qabyo. Ma ansixin karo dukumeentigii uu qoray.",
                    "Ansixiyaha (Approver): wuxuu hubiyaa xogta oo uu riixaa \"Ansixi oo bixi\". Waa inuu ahaadaa qof kale oo aan ahayn kii qoray.",
                    "Maamulaha (Admin): wuxuu arkaa amniga, warbixinnada, naqshadda iyo isticmaalayaasha wasaaradda.",
                ]),
            ]),
            ("2. Sida loo bixiyo dukumeenti cusub", [
                ("steps", [
                    "Guji \"Bixi dukumeenti\" oo dooro nooca dukumeentiga (tusaale: Shahaadada Dhalashada).",
                    "Ka buuxi xogta sida ay ugu qoran tahay warqadaha asalka ah. Magacyada ku qor si sax ah.",
                    "Haddii nidaamku ku ogeysiiyo \"Dukumeenti la mid ah ayaa jira\", hubi qofka hore. Haddii uu yahay qof kale, xaqiiji oo sii wad.",
                    "Gudbi. Dukumeentigu wuxuu noqonayaa qabyo (draft); lambarka diiwaangelinta si toos ah ayaa loo bixiyaa marka la ansixiyo.",
                    "Ansixiyuhu wuxuu furaa dukumeentiga, hubiyaa xogta, oo uu riixaa \"Ansixi oo bixi\".",
                    "Soo deji PDF-ka oo daabac. Waxa kale oo aad ku dirikartaa WhatsApp ama SMS.",
                ]),
            ]),
            ("3. Haddii shahaadada lunto", [
                ("steps", [
                    "Raadi dukumeentiga asalka ah (magaca ama lambarka diiwaangelinta).",
                    "Hubi aqoonsiga qofka codsanaya, oo hubi inuu yahay milkiilaha ama qaraabo la oggol yahay.",
                    "Fur dukumeentiga oo guji \"Bixi nuqul labaad\". Nuqulka wuxuu leeyahay calaamadda \"NUSKHAD LABAAD / DUPLICATE COPY\".",
                    "Ansixi oo bixi. Nuqulkii hore wuu sii ansax yahay ilaa aad jooji.",
                    "Haddii laga shakisan yahay in la xaday ama la been abuuri karo, guji \"Jooji dukumeentiga\" ka dib marka nuqulka cusub la bixiyo.",
                ]),
            ]),
            ("4. Sida loo saxo khalad (magac, taariikh)", [
                ("steps", [
                    "Haddii dukumeentigu weli yahay qabyo: guji \"Wax ka beddel qabyada\".",
                    "Haddii la bixiyay: guji \"Dib u bixi / cusboonaysii\". Nidaamku wuxuu abuurayaa nuqul cusub oo saxan, kii hore wuxuu noqonayaa \"la beddelay\".",
                    "Ansixi nuqulka cusub. Qof kale ayaa ansixinaya sida caadiga ah.",
                ]),
            ]),
            ("5. Sida loo joojiyo dukumeenti", [
                ("steps", [
                    "Fur dukumeentiga oo guji \"Jooji dukumeentiga\".",
                    "Qor sababta si cad (tusaale: la been abuuray, qalad weyn, lagu soo celiyay).",
                    "Marka la joojiyo, bogga xaqiijinta dadweynaha wuxuu tusayaa \"La joojiyay\". Tallaabadan dib looma celin karo, hubi hore.",
                ]),
            ]),
            ("6. Codsiyada online", [
                ("steps", [
                    "Dadku waxay ka buuxiyaan foomka bogga xaqiijinta (\"Codso\"). Waxay helaan lambar la socod APP-XXXXXXXX.",
                    "Fur \"Codsiyada online\" oo hubi xogta iyo lacagta.",
                    "Haddii ay sax tahay guji \"Aqbal\"; haddii kale \"Diid\" oo qor sabab. Codsigu weli maaha dukumeenti la ansixiyay.",
                    "Ka dib Ansixiyuhu wuxuu sameeyaa habka caadiga ah si loo bixiyo shahaadada.",
                ]),
            ]),
            ("7. Cusboonaysiinta iyo dhicitaanka", [
                ("bul", [
                    "Fur \"Dhacaya dhawaan\" si aad u aragto shatiyada iyo ogolaanshaha dhici doona.",
                    "Dooro dukumeentiyada oo guji \"Cusboonaysii\" si aad u abuurto nuqullo cusub, ama u dir ogeysiis WhatsApp/SMS.",
                ]),
            ]),
            ("8. Amniga", [
                ("bul", [
                    "Ha la wadaagin eraygaaga sirta ah; isticmaal xaqiijinta labada tallaabo (2FA).",
                    "Bogga \"Amniga\" (Maamule) wuxuu muujiyaa galitaannada qalab cusub iyo isku-dayada fashilmay.",
                    "Diiwaangeli lambarka warqadda amniga (paper serial) ee dukumeent kasta oo la daabaco.",
                    "Ka bax nidaamka marka aad dhammayso.",
                ]),
            ]),
            ("9. Liiska hubinta: dukumeenti lagu tuhunsan yahay inuu been yahay", [
                ("check", [
                    "Iskaan garee QR-ka ama ku qor lambarka bogga xaqiijinta. Ma muujinayaa \"ANSAX\"?",
                    "Is barbar dhig magaca, taariikhda iyo lambarka bogga iyo warqadda la hayo.",
                    "Haddii bogga uu leeyahay \"Lama helin\" ama \"La joojiyay\", ha aqbalin warqadda.",
                    "Hubi lambarka warqadda amniga (paper serial) haddii la diiwaangeliyay.",
                    "Qor magaca qofka, taariikhda iyo goobta, oo u gudbi Maamulaha.",
                    "Maamuluhu wuxuu fiiriyaa diiwaanka (Audit log) si uu u ogaado cidda bixisay.",
                    "Haddii la xaqiijiyo been abuur, jooji dukumeentiga oo ku wargeli maamulka sare.",
                ]),
            ]),
        ],
        "foot": "Fiiro gaar ah: qoraalkan waa in uu dib u eegaa qof afka Soomaaliga si fiican u yaqaan ka hor intaan si rasmi ah loo isticmaalin.",
    },
    "en": {
        "title": "Staff Guide: Document Verification System",
        "intro": "This guide is for Issuers, Approvers and Admins. It explains how to issue, approve, replace and revoke a document.",
        "sections": [
            ("1. Roles", [
                ("bul", [
                    "Issuer: enters the document details and creates a draft. Cannot approve a document they created.",
                    "Approver: checks the details and presses \"Approve and issue\". Must be a different person from the creator.",
                    "Admin: sees security, reports, design and the ministry's users.",
                ]),
            ]),
            ("2. Issuing a new document", [
                ("steps", [
                    "Click \"Issue document\" and choose the type (e.g. Birth Certificate).",
                    "Fill in the details exactly as on the original papers. Spell names carefully.",
                    "If the system warns \"A similar document already exists\", check the earlier record. If it is a different person, confirm and continue.",
                    "Submit. The document is a draft; the registration number is assigned automatically at approval.",
                    "The approver opens it, checks the details and presses \"Approve and issue\".",
                    "Download the PDF and print it. You can also send it by WhatsApp or SMS.",
                ]),
            ]),
            ("3. A lost certificate", [
                ("steps", [
                    "Find the original document (by name or registration number).",
                    "Check the identity of the applicant and that they are the holder or an authorised relative.",
                    "Open the document and click \"Issue duplicate copy\". The copy is marked \"DUPLICATE COPY / NUSKHAD LABAAD\".",
                    "Approve and issue. The original stays valid until you revoke it.",
                    "If it may have been stolen or could be misused, click \"Revoke document\" on the original once the new copy is issued.",
                ]),
            ]),
            ("4. Correcting a mistake (name, date)", [
                ("steps", [
                    "If the document is still a draft: click \"Edit draft\".",
                    "If already issued: click \"Reissue / renew\". The system creates a corrected new version; the old one becomes \"superseded\".",
                    "Approve the new version. A different person approves, as normal.",
                ]),
            ]),
            ("5. Revoking a document", [
                ("steps", [
                    "Open the document and click \"Revoke document\".",
                    "Write the reason clearly (e.g. forged, major error, returned).",
                    "Once revoked, the public verification page shows \"Revoked\". This cannot be undone, so check first.",
                ]),
            ]),
            ("6. Online applications", [
                ("steps", [
                    "People fill in the form on the verification site (\"Apply\") and get a tracking number APP-XXXXXXXX.",
                    "Open \"Online applications\" and check the details and the payment.",
                    "If correct, click \"Accept\"; otherwise \"Reject\" with a reason. An accepted application is still not an approved document.",
                    "An approver then follows the normal process to issue the certificate.",
                ]),
            ]),
            ("7. Renewals and expiry", [
                ("bul", [
                    "Open \"Expiring soon\" to see licences and permits that are about to expire.",
                    "Select documents and click \"Renew\" to create new versions, or send a WhatsApp/SMS reminder.",
                ]),
            ]),
            ("8. Security", [
                ("bul", [
                    "Never share your password; turn on two-factor login (2FA).",
                    "The \"Security\" page (admins) shows new-device sign-ins and failed attempts.",
                    "Record the paper serial of the security paper used for every printed document.",
                    "Log out when you finish.",
                ]),
            ]),
            ("9. Checklist: suspected fake document", [
                ("check", [
                    "Scan the QR code or type the code on the verification page. Does it say VALID?",
                    "Compare the name, date and number on the page with the paper in your hand.",
                    "If the page says \"Not found\" or \"Revoked\", do not accept the paper.",
                    "Check the paper serial number if one was recorded.",
                    "Write down the person's name, the date and the place, and pass it to the Admin.",
                    "The Admin checks the audit log to see who issued it.",
                    "If forgery is confirmed, revoke the document and inform senior management.",
                ]),
            ]),
        ],
        "foot": "",
    },
}


def get_guide(lang):
    return GUIDE["en" if lang == "en" else "so"]


def build_guide_pdf(lang):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, ListFlowable, ListItem
    from xml.sax.saxutils import escape

    g = get_guide(lang)
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, leading=21, textColor="#1f4fb5")
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, spaceBefore=10, spaceAfter=4, textColor="#1f4fb5")
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=10.5, leading=14)
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=g["title"])
    story = [Paragraph(escape(g["title"]), h1), Paragraph(escape(g["intro"]), body)]
    for title, blocks in g["sections"]:
        story.append(Paragraph(escape(title), h2))
        for kind, items in blocks:
            if kind == "steps":
                lf = ListFlowable([ListItem(Paragraph(escape(t), body)) for t in items], bulletType="1", bulletFontSize=10)
            elif kind == "check":
                lf = ListFlowable([ListItem(Paragraph(escape(t), body)) for t in items], bulletType="bullet", start="o")
            else:
                lf = ListFlowable([ListItem(Paragraph(escape(t), body)) for t in items], bulletType="bullet", start="•")
            story.append(lf)
    if g["foot"]:
        story += [Spacer(1, 8), Paragraph("<i>%s</i>" % escape(g["foot"]), body)]
    doc.build(story)
    return out.getvalue()
