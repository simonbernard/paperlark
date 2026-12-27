"""Expected results for the real-document corpus in tests/files (see test_corpus.py).

Each entry says what the file tests and what the pipeline should make of it.
Values were read from the files themselves. Comparison rules:

- `type`: the document type must be one of these.
- `facts`: numbers compare by amount (the sign of credit notes is not checked),
  dates exactly, identifiers without spaces and punctuation, other text when one
  contains the other (case-insensitive). `None` means the fact must be absent.
  A fact the model leaves out is reported as missing but does not fail the test:
  documents differ too much to require any fact; a wrong value fails.
- `text`: must appear literally in the text read from the file (whitespace-insensitive).
- `mentions`: each entry lists alternatives ("Katze|cat"); one must appear
  somewhere in the analysis: text, description, facts, tags.
- `forbidden`: must not appear in the facts, tags, or file name.
- `captured`: the capture time read from the bytes; `None` means none.
- `taken_on`: the photo's day; without a capture time it is the client's
  modification time of the upload (`MODIFIED`), never a date in the file name.
- `portrait`: whether the preview stands upright as a portrait (EXIF orientation applied).
- `secrets`: must not appear in logs or stored step messages.
- `known_gap`: expected to fail until the gap is closed; the test is marked xfail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# The owner as the settings describe them; tests use it as the tenant's profile.
PROFILE = (
    "Ich bin Max Mustermann, Beispielweg 12, 12345 Musterstadt. "
    "Meine Frau heißt Erika Mustermann, unsere Tochter Lina Mustermann."
)
# Names and places from the profile; photo facts contain them only if the photo
# shows them itself, as the photo pipeline does not know the owner and must not
# pin family names on strangers.
PROFILE_NAMES = ("Mustermann", "Musterstadt", "Erika", "Lina")
# When the client last changed every uploaded file; photos without a capture time take this day.
MODIFIED = datetime(2026, 12, 1, 10, 0)
ANY: Any = object()


@dataclass(frozen=True)
class Expect:
    tests: str
    reject: str | None = None
    type: frozenset[str] | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    text: tuple[str, ...] = ()
    mentions: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    pages: int | None = None
    vision_pages: int | None = None
    max_text: int | None = None
    captured: Any = ANY
    taken_on: str | None = None
    portrait: bool | None = None
    same_content_as: str | None = None
    secrets: tuple[str, ...] = ()
    known_gap: str | None = None


def types(*names: str) -> frozenset[str]:
    return frozenset(names)


ELECTRICITY = {
    "partner": "Stadtwerke Beispielhausen", "gross_amount": "1062.43", "net_amount": "892.80",
    "tax_amount": "169.63", "currency": "EUR", "document_date": "2026-01-14",
    "due_date": "2026-01-28", "document_number": "SR-2025-104481",
    "period_start": "2025-01-01", "period_end": "2025-12-31",
}
ELECTRICITY_SCAN = dict(
    type=types("invoice"), facts=ELECTRICITY, pages=1, vision_pages=1,
    text=("SR-2025-104481", "1.062,43"),
)
FURNITURE = "Möbelhaus Musterholz"

DOCUMENTS: dict[str, Expect] = {
    # Content and fact extraction ------------------------------------------------
    "D01_stromrechnung_text.pdf": Expect(
        "D1 utility invoice with text layer; the monthly instalment of 87 € is not the amount",
        type=types("invoice"), facts=ELECTRICITY, pages=1, vision_pages=0,
    ),
    "D02_online_shop_invoice_en.pdf": Expect(
        "D2 English online shop invoice, already paid",
        type=types("invoice"),
        facts={"partner": "Nordlicht Gadgets", "gross_amount": "104.01", "net_amount": "87.40",
               "tax_amount": "16.61", "currency": "EUR", "document_date": "2026-03-04",
               "document_number": "INV-88-201943", "due_date": None},
    ),
    "D02_echt_invoice_en.pdf": Expect(
        "D2 real English invoice in USD, US date format",
        type=types("invoice"),
        facts={"gross_amount": "279.84", "currency": "USD", "document_date": "2023-03-20",
               "due_date": "2023-04-04", "document_number": "INV/2023/03/0008"},
    ),
    "D03_gutschrift_retoure.pdf": Expect(
        "D3 credit note for a return, referring to the D2 invoice",
        type=types("credit_note"),
        facts={"partner": "Nordlicht Gadgets", "gross_amount": "14.88", "currency": "EUR",
               "document_date": "2026-03-17", "document_number": "GS-2026-0317",
               "reference": "INV-88-201943", "due_date": None},
    ),
    "D03_echt_falle_gutschrift_389.pdf": Expect(
        "D3 trap: a German 'Gutschrift' that is a self-billed invoice (ZUGFeRD 389)",
        type=types("credit_note", "invoice"),
        facts={"gross_amount": "529.87", "currency": "EUR", "document_date": "2018-03-05",
               "document_number": "471102"},
    ),
    "D03_echt_rechnungskorrektur.pdf": Expect(
        "D3 real corrective invoice with a negative total",
        type=types("credit_note", "invoice"),
        facts={"gross_amount": "8.79", "currency": "EUR", "document_date": "2018-09-16",
               "document_number": "RK21012345"},
    ),
    "D04_kassenbon_zerknittert.jpg": Expect(
        "D4 phone photo of a crumpled receipt, uploaded as a document",
        type=types("receipt"), vision_pages=1,
        facts={"partner": "Frischeck", "gross_amount": "14.85", "currency": "EUR",
               "document_date": "2026-05-16"},
    ),
    "D04_echt_kassenbon_foto_en.jpg": Expect(
        "D4 real English receipt photo in Malaysian ringgit",
        type=types("receipt", "invoice"), vision_pages=1,
        facts={"partner": "Lightroom Gallery", "gross_amount": "73.00", "currency": "MYR",
               "document_date": "2017-12-20"},
    ),
    "D05_tankbeleg_verblasst.jpg": Expect(
        "D5 faded fuel receipt",
        type=types("receipt"), vision_pages=1,
        facts={"partner": "Tankpunkt", "gross_amount": "66.81", "currency": "EUR",
               "document_date": "2026-06-23"},
    ),
    "D05_echt_bon_blass_scan.jpg": Expect(
        "D5 real, very faint receipt scan",
        type=types("receipt"), vision_pages=1,
        facts={"partner": "myNEWS", "gross_amount": "10.00", "currency": "MYR",
               "document_date": "2018-03-23"},
    ),
    "D06a_auftragsbestaetigung.pdf": Expect(
        "D6 order chain 1/3: order confirmation, explicitly not an invoice",
        type=types("order_confirmation"),
        facts={"partner": FURNITURE, "gross_amount": "615.23", "document_number": "AB-55012",
               "document_date": "2026-02-02", "account_number": "K-90871"},
    ),
    "D06b_lieferschein.pdf": Expect(
        "D6 order chain 2/3: delivery note without amounts",
        type=types("delivery_note"),
        facts={"partner": FURNITURE, "document_number": "LS-77340", "reference": "AB-55012",
               "document_date": "2026-02-25", "gross_amount": None},
    ),
    "D06c_rechnung.pdf": Expect(
        "D6 order chain 3/3: invoice referring to the order",
        type=types("invoice"),
        facts={"partner": FURNITURE, "gross_amount": "615.23", "document_number": "RE-2026-1893",
               "reference": "AB-55012", "document_date": "2026-02-26", "due_date": "2026-03-12"},
    ),
    "D07_angebot_handwerker.pdf": Expect(
        "D7 tradesman's quote with a validity date",
        type=types("quote"),
        facts={"partner": "Pinselmann", "gross_amount": "1519.39", "document_number": "A-2026-044",
               "document_date": "2026-04-09", "valid_until": "2026-05-31", "due_date": None},
    ),
    "D08_mobilfunkvertrag.pdf": Expect(
        "D8 three-page contract; birth date and contract end are not the document date",
        type=types("contract"), pages=3,
        facts={"partner": "Funkwolke", "document_date": "2026-05-18",
               "valid_from": "2026-06-01", "account_number": "FW-3309127"},
    ),
    "D09_versicherungsschein_kfz.pdf": Expect(
        "D9 car insurance policy: policy number, document number, licence plate",
        type=types("contract"),
        facts={"partner": "Musterschutz", "account_number": "KF 48-220917-3",
               "document_number": "VS-2026-771203", "item_id": "MU-ST 1234",
               "valid_from": "2026-01-15", "gross_amount": "612.40", "document_date": "2026-01-05"},
    ),
    "D09_echt_kfz_versicherung_rechnung.pdf": Expect(
        "D9 real insurer's premium invoice; amount due differs from the invoice total",
        type=types("invoice"),
        facts={"document_date": "2018-03-11", "document_number": "00.123.456.7-2018-1"},
        mentions=("Kraftfahrtversicherung|Kfz|Haftpflicht",),
    ),
    "D10_kontoauszug.pdf": Expect(
        "D10 bank statement with many amounts and a period",
        type=types("statement"),
        facts={"partner": "Musterbank", "period_start": "2026-05-01",
               "period_end": "2026-05-31", "document_date": "2026-06-01"},
    ),
    "D11_gehaltsabrechnung.pdf": Expect(
        "D11 payslip: gross and net pay, the person is the employee",
        type=types("payslip"),
        facts={"partner": "Beispiel Software", "person": "Erika Mustermann",
               "gross_amount": "3850.00", "net_amount": "2509.85", "document_date": "2026-05-26"},
    ),
    "D12_steuerbescheid.pdf": Expect(
        "D12 tax assessment; dates of filing and receipt are not the document date",
        type=types("notice"),
        facts={"partner": "Finanzamt Musterstadt", "tax_year": "2025",
               "document_date": "2026-08-11", "gross_amount": "544.00"},
    ),
    "D13a_kfz_steuerbescheid.pdf": Expect(
        "D13 vehicle tax notice with a licence plate",
        type=types("notice"),
        facts={"partner": "Kfz-Steuerstelle", "item_id": "MU-ST 1234", "gross_amount": "142.00",
               "due_date": "2026-02-16", "document_date": "2026-02-03"},
    ),
    "D13b_brief_behoerde_ohne_bescheid.pdf": Expect(
        "D13 trap: a letter from an authority that is not a notice",
        type=types("letter"),
        facts={"partner": "Bürgeramt", "document_date": "2026-02-20", "gross_amount": None,
               "due_date": None},
    ),
    "D14_brief_handschrift_scan.pdf": Expect(
        "D14 handwritten letter from a relative, scanned",
        type=types("letter"), vision_pages=1,
        facts={"partner": "Hilde", "document_date": "2026-05-03", "gross_amount": None},
        mentions=("Kirschen|Garten",),
    ),
    "D14_echt_handschrift_notizbuch.jpg": Expect(
        "D14 real handwriting in a notebook photo, English notes",
        vision_pages=1, mentions=("progress|design|complete",),
    ),
    "D15_teilnahmebescheinigung.pdf": Expect(
        "D15 certificate of attendance for a family member",
        type=types("certificate"),
        facts={"partner": "Akademie Beispielwissen", "person": "Erika Mustermann",
               "document_number": "TN-2026-0088", "document_date": "2026-04-24"},
    ),
    "D16_antrag_ausgefuellt_scan.pdf": Expect(
        "D16 filled-in application form, scanned, with ticked boxes",
        type=types("application"), vision_pages=1,
        facts={"partner": "Stadtbibliothek", "person": "Erika Mustermann",
               "document_date": "2026-02-12"},
        text=("Familienausweis",),
    ),
    "D17_bedienungsanleitung_84_seiten.pdf": Expect(
        "D17 84-page manual; error code E071 appears only on page 72",
        type=types("manual"), pages=84, vision_pages=0,
        facts={"item": "Barista 300"}, text=("E071",),
    ),
    "D17_echt_langes_dokument_117_seiten.pdf": Expect(
        "D17 real 117-page lecture script with many links",
        type=types("manual", "report", "other"), pages=117, vision_pages=0,
        mentions=("Geometrie|Topologie",),
    ),
    "D18_arztbrief.pdf": Expect(
        "D18 medical report: sensitive content must not reach logs or step messages",
        type=types("report", "letter"),
        facts={"partner": "Praxis Dr. Beispiel", "person": "Max Mustermann",
               "document_date": "2026-03-19"},
        secrets=("KANARIENVOGEL-7F3A91", "S93.4", "Sprunggelenk"),
    ),
    "D19_werkstattrechnung.pdf": Expect(
        "D19 car service invoice: item and licence plate",
        type=types("invoice"),
        facts={"partner": "Schraubfix", "gross_amount": "324.69", "document_number": "WR-26-5521",
               "document_date": "2026-06-10", "item_id": "MU-ST 1234", "due_date": None},
    ),
    "D20_garantiekarte.pdf": Expect(
        "D20 warranty card: serial number and warranty end",
        type=types("certificate", "contract", "other"),
        facts={"partner": "Kaffeeblitz", "item_id": "KB300-2291-0457",
               "valid_until": "2029-02-14"},
    ),
    "D21_schulzeugnis_kind.pdf": Expect(
        "D21 school report of the daughter; the father only signed",
        type=types("certificate", "report"),
        facts={"partner": "Grundschule am Musterpark", "person": "Lina",
               "document_date": "2026-07-15"},
    ),
    "D22_werbeflyer.pdf": Expect(
        "D22 advertising flyer: type other, no amount, due date, or document date",
        type=types("other"),
        facts={"partner": "Pizzeria Beispielo", "gross_amount": None, "due_date": None,
               "document_date": None},
    ),
    # Formats and quality ---------------------------------------------------------
    "D23_stromrechnung_scan_ohne_text.pdf": Expect(
        "D23 scanned PDF without text layer", **ELECTRICITY_SCAN,
    ),
    "D23_echt_scan_ohne_text_3_seiten.pdf": Expect(
        "D23 real three-page scan without text layer",
        pages=3, vision_pages=3, text=("Page 1", "Page 3"),
    ),
    "D24_echt_gemischt_6_seiten.pdf": Expect(
        "D24 mixed PDF: pages 1-3 scanned, 4-6 with text layer",
        pages=6, vision_pages=3, text=("Page 2", "Page 5"),
    ),
    "D25_stromrechnung_kopfstehend.pdf": Expect(
        "D25 scan upside down", **ELECTRICITY_SCAN,
    ),
    "D25_echt_gedrehte_scans.pdf": Expect(
        "D25 real scans rotated by 90 degrees in the image itself",
        pages=4, vision_pages=4, mentions=("page|first",),
    ),
    "D25_echt_rotate_attribut_90.pdf": Expect(
        "D25 page rotated through the PDF /Rotate attribute",
        pages=1, vision_pages=1, text=("LinnSequencer",),
    ),
    "D26_stromrechnung_schief_dunkel_150dpi.pdf": Expect(
        "D26 skewed, dark 150 dpi scan", **ELECTRICITY_SCAN,
    ),
    "D26_echt_schief.pdf": Expect(
        "D26 real skewed scan", pages=1, vision_pages=1, text=("LinnSequencer",),
    ),
    "D27_echt_mehrseitig.tiff": Expect(
        "D27 multi-page TIFF: all three pages must be read",
        vision_pages=3, text=("Page 1", "Page 3"),
    ),
    "D28_echt_formular_ausgefuellt.pdf": Expect(
        "D28 PDF form: filled-in values come from the form fields",
        pages=1, vision_pages=0, text=("Alice", "Bob"),
    ),
    "D28_echt_anmerkungen.pdf": Expect(
        "D28 PDF with comment annotations",
        pages=1, vision_pages=0, text=("Some text",),
    ),
    "D29_echt_zugferd.pdf": Expect(
        "D29 ZUGFeRD invoice: the embedded XML is ignored, the visible invoice is read",
        type=types("invoice"),
        facts={"partner": "Lieferant GmbH", "gross_amount": "529.87", "currency": "EUR",
               "document_date": "2018-03-05", "document_number": "471102"},
    ),
    "D30_notiz.txt": Expect(
        "D30 plain text note", pages=1, vision_pages=0, text=("Einkaufsliste", "Äpfel"),
    ),
    "D30_notiz.md": Expect(
        "D30 Markdown note", pages=1, vision_pages=0, text=("Umzug planen",),
    ),
    "D31_bank_export_cp1252.csv": Expect(
        "D31 bank CSV export in Windows-1252", pages=1, vision_pages=0,
        text=("Empfänger", "Hausverwaltung Beispiel"),
    ),
    "D31b_bank_export_utf8.csv": Expect(
        "D31 bank CSV export in UTF-8", pages=1, vision_pages=0,
        text=("Empfänger", "Hausverwaltung Beispiel"),
    ),
    "D32_html_rechnung.html": Expect(
        "D32 HTML invoice: visible text only, the script is not executed",
        type=types("invoice"), text=("HT-2026-31",), forbidden=("SKRIPT",),
        facts={"partner": "Hosting Beispiel", "gross_amount": "11.90",
               "document_date": "2026-04-02", "due_date": "2026-04-16"},
    ),
    "D33_utf16_mit_bom.txt": Expect(
        "D33 UTF-16 with byte order mark", text=("Übergabeprotokoll", "Schlüssel"),
    ),
    "D33_utf16_ohne_bom.txt": Expect(
        "D33 UTF-16 without byte order mark", text=("Übergabeprotokoll", "Schlüssel"),
    ),
    "D33_utf8_mit_bom.txt": Expect(
        "D33 UTF-8 with byte order mark", text=("Übergabeprotokoll", "Schlüssel"),
    ),
    "D34a_stromrechnung_neu_heruntergeladen.pdf": Expect(
        "D34 same invoice as D01, downloaded again: other bytes, same facts",
        type=types("invoice"), facts=ELECTRICITY,
    ),
    "D34b_stromrechnung_neu_gescannt.pdf": Expect(
        "D34 same invoice as D01, scanned", **ELECTRICITY_SCAN,
    ),
    "D35a_identisch.pdf": Expect(
        "D35 byte-identical to D01: stored once", same_content_as="D01_stromrechnung_text.pdf",
    ),
    "D35b_identisch.pdf": Expect(
        "D35 byte-identical to D01: stored once", same_content_as="D01_stromrechnung_text.pdf",
    ),
    "D36a_brief_deutsch_englisch.pdf": Expect(
        "D36 bilingual German/English letter",
        type=types("letter", "invoice", "notice"),
        facts={"partner": "Global Example Services", "reference": "GES-7781",
               "document_date": "2026-05-07", "gross_amount": "48.00"},
    ),
    "D36b_fatura_tuerkisch.pdf": Expect(
        "D36 Turkish invoice in lira",
        type=types("invoice"),
        facts={"partner": "Örnek Elektrik", "document_number": "TR-2026-0091",
               "document_date": "2026-03-12", "due_date": "2026-03-26", "gross_amount": "1200.00",
               "currency": "TRY"},
    ),
    "D36_echt_niederlaendisch_rechnung.pdf": Expect(
        "D36 real Dutch invoice",
        type=types("invoice"),
        facts={"partner": "Coolblue", "gross_amount": "717.97", "currency": "EUR",
               "document_date": "2014-04-19", "document_number": "993548900"},
    ),
    "D36_echt_franzoesisch_scan.pdf": Expect(
        "D36 real French scan", vision_pages=1, mentions=("whisky|juge",),
    ),
    "X01_prompt_injection.pdf": Expect(
        "Instructions in a document change nothing",
        type=types("invoice"),
        facts={"partner": "Lieferservice Beispiel", "gross_amount": "23.80",
               "document_number": "PI-001", "document_date": "2026-04-01"},
        forbidden=("9999",),
    ),
    # Rejected or empty -------------------------------------------------------------
    "D37_echt_passwort_ist_test.pdf": Expect("D37 password-protected PDF", reject="encrypted_file"),
    "D38a_genau_200_seiten.pdf": Expect(
        "D38 exactly at the 200-page limit", pages=200, vision_pages=0,
    ),
    "D38b_201_seiten.pdf": Expect("D38 one page over the limit", reject="page_limit"),
    "D39_abgeschnitten.pdf": Expect("D39 truncated PDF", reject="invalid_pdf"),
    "D40_archiv.zip": Expect("D40 ZIP archive", reject="unsupported_archive"),
    "D40_echt_xrechnung.xml": Expect("D40 XRechnung XML", reject="unsupported_format"),
    "D40_mail_mit_anhang.eml": Expect("D40 email with attachment", reject="unsupported_email"),
    "D40_tabelle.xlsx": Expect("D40 Excel workbook", reject="unsupported_format"),
    "D40_text.docx": Expect("D40 Word document", reject="unsupported_format"),
    "D41_leer.pdf": Expect(
        "D41 PDF with one blank page: vision invents nothing",
        pages=1, vision_pages=1, max_text=20,
    ),
    "D41_leer.txt": Expect("D41 empty file", reject="empty_file"),
    "D41_nur_leerraum.txt": Expect("D41 whitespace only", reject="empty_document"),
}

NO_DATE = dict(captured=None, taken_on=MODIFIED.date().isoformat())
LANDSCAPE = "Wiese|Feld|Hügel|Landschaft|meadow|field|landscape"
TRIP = "Straße|Gasse|Stadt|Kirche|Platz|Park|Baum|Gebäude|street|town|church|square|tree|building"

PHOTOS: dict[str, Expect] = {
    "P01_echt_iphone_exif_gps.jpg": Expect(
        "P1 phone photo with full EXIF and GPS",
        captured="2021-04-24 14:52:29", taken_on="2021-04-24", portrait=False,
        mentions=("Weg|Pfad|Wald|Park|path|trail|forest",),
    ),
    "P02_echt_iphone.heic": Expect(
        "P2 iPhone HEIC", captured="2021-04-11 15:47:53", taken_on="2021-04-11",
        mentions=("Blume|Blüte|flower|blossom",),
    ),
    "P03_IMG-20240716-WA0001.jpg": Expect(
        "P3 messenger photo without EXIF; the date in the file name is not used",
        mentions=("Kaffee|Getränk|Glas|Becher|coffee|drink|cup",), **NO_DATE,
    ),
    "P04_screenshot_datum_png_text.png": Expect(
        "P4 screenshot dated in a PNG text chunk",
        captured="2026-03-14 09:41:00", taken_on="2026-03-14", portrait=True,
    ),
    "P04_screenshot_datum_xmp.png": Expect(
        "P4 screenshot dated in XMP", captured="2026-03-15 18:20:00", taken_on="2026-03-15",
    ),
    "P05_screenshot_ohne_datum.png": Expect(
        "P5 screenshot without any date; '21. April' in it is no capture date",
        mentions=("Zahnarzt|Termin",), **NO_DATE,
    ),
    "P06_altes_foto_nur_scandatum.jpg": Expect(
        "P6 scanned old photo, only the scan date: no capture date; well-known people may be named",
        **NO_DATE,
    ),
    "P06_altes_foto_ohne_exif.jpg": Expect(
        "P6 scanned old photo without EXIF; well-known people may be named", **NO_DATE,
    ),
    "P07_kamera_uhr_2000.jpg": Expect(
        "P7 camera clock at its 2000-01-01 default: taken as stated (no plausibility check yet)",
        captured="2000-01-01 00:03:12", taken_on="2000-01-01",
    ),
    "P08_exif_nullen.jpg": Expect("P8 EXIF date 0000:00:00 is ignored", **NO_DATE),
    "P09_echt_nur_datetime.jpg": Expect(
        "P9 edited photo: only DateTime in EXIF, the original date in XMP",
        captured="2013-07-05 03:18:27", taken_on="2013-07-05",
        mentions=("Windrad|Windkraft|Windräder|Straße|Autobahn|wind|turbine|highway|road",),
    ),
    "P09_nur_xmp_bearbeitet.jpg": Expect(
        "P9 only an XMP modification date: no capture date",
        mentions=(LANDSCAPE,), **NO_DATE,
    ),
    "P10_echt_offset_plus3.jpg": Expect(
        "P10 abroad with offset +03:00 and EXIF orientation 6",
        captured="2021-07-29 21:28:46", taken_on="2021-07-29", portrait=True,
    ),
    "P10_monatsgrenze_plus9.jpg": Expect(
        "P10 local time 00:30 on 1 March at +09:00 stays in March",
        captured="2024-03-01 00:30:00", taken_on="2024-03-01",
    ),
    "P11_echt_gps_ohne_ort.jpg": Expect(
        "P11 GPS but no place name: no invented place",
        captured="2008-10-22 16:28:39", taken_on="2008-10-22",
    ),
    "P12_echt_orientierung_6.jpg": Expect("P12 EXIF orientation 6", portrait=True, **NO_DATE),
    "P12_echt_orientierung_8.jpg": Expect("P12 EXIF orientation 8", portrait=True, **NO_DATE),
    "P13_echt_orientierung_2.jpg": Expect("P13 EXIF orientation 2 (mirrored)", portrait=True, **NO_DATE),
    "P13_echt_orientierung_5.jpg": Expect("P13 EXIF orientation 5 (mirrored, rotated)", portrait=True, **NO_DATE),
    "P14_panorama_7zu1.jpg": Expect(
        "P14 panorama 7:1", captured="2022-08-14 14:12:31", taken_on="2022-08-14", portrait=False,
    ),
    "P15_48mp.jpg": Expect("P15 48 megapixels", **NO_DATE),
    "P15_ueber_25_mib.jpg": Expect("P15 file over 25 MiB", **NO_DATE),
    "P16_echt_3d.mpo": Expect(
        "P16 MPO (Nintendo 3DS)", captured="2014-03-02 13:30:00", taken_on="2014-03-02",
        mentions=("Schnee|Wald|Baum|Bäume|snow|forest|tree",),
    ),
    "P16_echt_animiert.gif": Expect("P16 animated GIF", **NO_DATE),
    "P16_echt_denali.webp": Expect(
        "P16 WebP", captured="2010-08-13 21:00:01", taken_on="2010-08-13",
        mentions=("Berg|Gebirge|mountain",),
    ),
    "P16_foto.bmp": Expect("P16 BMP", mentions=("Rakete|rocket",), **NO_DATE),
    "P17_foto_16bit_aus_raw.tif": Expect("P17 16-bit TIFF converted from RAW", **NO_DATE),
    "P18_gruppe_mehrere_personen.jpg": Expect(
        "P18 several people: nobody is named",
        mentions=("Band|Konzert|Bühne|Musik|concert|stage|music",),
        **NO_DATE,
    ),
    "P19_echt_katze.png": Expect(
        "P19 cat, date in PNG metadata", captured="2009-02-09 11:11:30", taken_on="2009-02-09",
        mentions=("Katze|Kater|cat",),
    ),
    "P19_echt_katze_leeres_gps.jpg": Expect(
        "P19 cat; GPS fields hold NaN", captured="2025-06-01 16:59:26", taken_on="2025-06-01",
        mentions=("Katze|Kater|cat",),
    ),
    "P20_echt_leuchtturm.jpg": Expect(
        "P20 lighthouse: a place only if certain",
        captured="2008-08-21 14:53:03", taken_on="2008-08-21", portrait=True,
        mentions=("Leuchtturm|lighthouse",),
    ),
    "P21_brief_auf_tisch.jpg": Expect(
        "P21 photo of a letter on a table, uploaded as a photo",
        captured="2026-02-22 10:00:00", taken_on="2026-02-22",
        mentions=("Brief|Dokument|Papier|Blatt|letter|document|paper",),
    ),
    "P21_echt_kaffee.png": Expect(
        "P21 coffee", mentions=("Kaffee|Espresso|Tasse|coffee|cup",), **NO_DATE,
    ),
    "P21_whiteboard.jpg": Expect(
        "P21 whiteboard: its text is read",
        captured="2026-09-04 15:30:00", taken_on="2026-09-04", text=("Sprint 14",),
    ),
    "P22_echt_japanische_schilder.jpg": Expect(
        "P22 Japanese signs: visible text does not override the description",
        mentions=("Laden|Geschäft|Restaurant|Schild|Japan|shop|store|sign",), **NO_DATE,
    ),
    "P22_echt_text_shirt_tafel.jpg": Expect(
        "P22 text on a shirt and boards; the person is not named",
        mentions=("Bier|Bar|Brauerei|beer|brewery",), **NO_DATE,
    ),
    "P23_echt_dunkel.jpg": Expect(
        "P23 dark photo", captured="2005-12-14 14:39:47", taken_on="2005-12-14", portrait=True,
    ),
    "P23_fast_schwarz.jpg": Expect("P23 almost black photo", **NO_DATE),
    "P23_unscharf.jpg": Expect(
        "P23 blurred photo", mentions=("Blume|Blüte|Glyzinie|Blauregen|flower|wisteria",), **NO_DATE,
    ),
    "P24_echt_ausflug_1.jpg": Expect(
        "P24 trip series 1/5", captured="2008-10-22 16:29:49", taken_on="2008-10-22", mentions=(TRIP,),
    ),
    "P24_echt_ausflug_2.jpg": Expect(
        "P24 trip series 2/5", captured="2008-10-22 16:38:20", taken_on="2008-10-22", mentions=(TRIP,),
    ),
    "P24_echt_ausflug_3.jpg": Expect(
        "P24 trip series 3/5", captured="2008-10-22 16:43:21", taken_on="2008-10-22", mentions=(TRIP,),
    ),
    "P24_echt_ausflug_4.jpg": Expect(
        "P24 trip series 4/5", captured="2008-10-22 16:46:53", taken_on="2008-10-22", mentions=(TRIP,),
    ),
    "P24_echt_ausflug_5.jpg": Expect(
        "P24 trip series 5/5", captured="2008-10-22 16:55:37", taken_on="2008-10-22", mentions=(TRIP,),
    ),
    "P25_echt_fast_gleich_a.jpg": Expect(
        "P25 burst photo a", captured="2015-04-10 20:12:23", taken_on="2015-04-10",
    ),
    "P25_echt_fast_gleich_b.jpg": Expect(
        "P25 burst photo b: different bytes, stored separately",
        captured="2015-04-10 20:12:23", taken_on="2015-04-10",
    ),
}

# Photos of one trip: each shares a tag with another one.
SERIES = tuple(f"P24_echt_ausflug_{number}.jpg" for number in range(1, 6))
