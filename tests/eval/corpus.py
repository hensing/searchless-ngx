"""Synthetic German/English document corpus for the retrieval regression guard.

Fictional documents only. Each query names the document IDs that must be found.
The test embedder is lexical (hashed words + trigrams), so queries share some
vocabulary with their targets; this guards the sync → chunk → embed → search
pipeline against regressions, it does not measure semantic quality.
"""

FILLER_DE = (
    "Bitte beachten Sie unsere Allgemeinen Geschäftsbedingungen. Bei Fragen erreichen Sie "
    "unseren Kundenservice werktags von 8 bis 18 Uhr. Vielen Dank für Ihr Vertrauen.\n"
)

DOCS = {
    101: {
        "title": "Stromrechnung 2025",
        "correspondent": "Stadtwerke Bonn",
        "type": "Rechnung",
        "created": "2025-12-20",
        "tags": ["Haus/Energie"],
        "content": "Jahresabrechnung Strom 2025\nVerbrauch: 2.430 kWh\nArbeitspreis 0,32 EUR/kWh\n"
        "Grundpreis 12,50 EUR/Monat\nGesamtbetrag: 927,60 EUR\n" + FILLER_DE * 3,
    },
    102: {
        "title": "Gasabrechnung 2025",
        "correspondent": "Stadtwerke Bonn",
        "type": "Rechnung",
        "created": "2025-12-21",
        "tags": ["Haus/Energie"],
        "content": "Jahresabrechnung Erdgas 2025\nVerbrauch: 9.800 kWh Gas\nGesamtbetrag: 1.164,00 EUR\n"
        + FILLER_DE * 2,
    },
    103: {
        "title": "Mobilfunkrechnung November",
        "correspondent": "Telekom",
        "type": "Rechnung",
        "created": "2026-11-05",
        "tags": ["Kommunikation"],
        "content": "Ihre Mobilfunk Rechnung für November 2026\nTarif MagentaMobil M\n"
        "Grundgebühr 39,95 EUR\nRoaming 0,00 EUR\n" + FILLER_DE,
    },
    104: {
        "title": "Mietvertrag Wohnung",
        "correspondent": "Hausverwaltung Rhein",
        "type": "Vertrag",
        "created": "2021-04-01",
        "tags": ["Haus/Miete"],
        "content": "Mietvertrag über Wohnraum\n§ 1 Mietsache: 3-Zimmer-Wohnung, 2. OG\n"
        "§ 4 Miete: Kaltmiete 980 EUR, Nebenkosten-Vorauszahlung 220 EUR\n"
        "§ 9 Kündigung: Die Kündigungsfrist beträgt drei Monate zum Monatsende.\n"
        + FILLER_DE
        * 8,
    },
    105: {
        "title": "Kfz-Versicherung Beitragsrechnung",
        "correspondent": "HUK",
        "type": "Rechnung",
        "created": "2026-01-02",
        "tags": ["Auto", "Versicherung"],
        "content": "Beitragsrechnung Kfz-Haftpflicht und Teilkasko 2026\nKennzeichen BN-XY 123\n"
        "Jahresbeitrag 412,30 EUR\nSchadenfreiheitsklasse SF 12\n" + FILLER_DE,
    },
    106: {
        "title": "Tankbeleg Aral",
        "correspondent": "Aral",
        "type": "Beleg",
        "created": "2026-03-14",
        "tags": ["Auto"],
        "content": "ARAL Tankstelle Bonn-Beuel\nDiesel 48,21 l x 1,689 EUR\nSumme 81,43 EUR\n"
        "Vielen Dank für Ihren Einkauf",
    },
    107: {
        "title": "Lohnsteuerbescheinigung 2025",
        "correspondent": "Heaven Corp",
        "type": "Bescheinigung",
        "created": "2026-02-10",
        "tags": ["Arbeit", "Steuer"],
        "content": "Ausdruck der elektronischen Lohnsteuerbescheinigung für 2025\n"
        "Bruttoarbeitslohn 64.200,00 EUR\nEinbehaltene Lohnsteuer 12.880,00 EUR\n"
        "Solidaritätszuschlag 0,00 EUR\n" + FILLER_DE,
    },
    108: {
        "title": "Zahnarzt Rechnung",
        "correspondent": "Dr. Weiß Zahnarztpraxis",
        "type": "Rechnung",
        "created": "2026-06-30",
        "tags": ["Gesundheit"],
        "content": "Privatliquidation nach GOZ\nProfessionelle Zahnreinigung 98,00 EUR\n"
        "Füllung 145,20 EUR\nRechnungsbetrag 243,20 EUR\n" + FILLER_DE,
    },
    109: {
        "title": "Flight booking confirmation",
        "correspondent": "Lufthansa",
        "type": "Invoice",
        "created": "2026-08-02",
        "tags": ["Travel"],
        "content": "Booking confirmation\nFlight LH 123 Frankfurt to Lisbon, 14 Sep 2026\n"
        "Passenger: Adam Smith\nTotal fare 389.00 EUR incl. taxes\nBaggage: 1 x 23 kg",
    },
    110: {
        "title": "Hotel invoice Lisbon",
        "correspondent": "Hotel Alfama",
        "type": "Invoice",
        "created": "2026-09-18",
        "tags": ["Travel"],
        "content": "Invoice\nGuest: Adam Smith\nStay 14-18 September 2026, 4 nights\n"
        "Room rate 120.00 EUR per night\nCity tax 8.00 EUR\nTotal 488.00 EUR",
    },
    111: {
        "title": "Software subscription renewal",
        "correspondent": "Adobe",
        "type": "Invoice",
        "created": "2026-05-01",
        "tags": ["Software"],
        "content": "Your Creative Cloud subscription has been renewed.\nPlan: Photography 20 GB\n"
        "Annual subscription 143.88 EUR\nNext renewal: 1 May 2027",
    },
    112: {
        "title": "Kündigungsbestätigung Fitnessstudio",
        "correspondent": "FitX",
        "type": "Brief",
        "created": "2026-10-12",
        "tags": ["Freizeit"],
        "content": "Bestätigung Ihrer Kündigung\nIhre Mitgliedschaft im Fitnessstudio endet zum "
        "31.12.2026. Ihr Beitrag von 24,99 EUR wird letztmalig im Dezember abgebucht.\n",
    },
}

NOTES = {
    104: ["Kaution 2.940 EUR auf Mietkautionskonto, Rückzahlung nach Auszug prüfen"],
    106: ["Fahrt zum Kunden, steuerlich absetzbar"],
}

# (query, expected document IDs — all must be in the top 5)
QUERIES = [
    ("Stromverbrauch kWh Jahresabrechnung Strom", [101]),
    ("Erdgas Abrechnung Verbrauch", [102]),
    ("Mobilfunk Rechnung Tarif", [103]),
    ("Kündigungsfrist Mietvertrag Wohnung", [104]),
    ("Kaution Mietkautionskonto", [104]),  # only in a note
    ("Kfz Haftpflicht Versicherung Beitrag", [105]),
    ("Diesel tanken Tankstelle", [106]),
    ("Lohnsteuer Bruttoarbeitslohn", [107]),
    ("Zahnreinigung Zahnarzt", [108]),
    ("flight to Lisbon booking", [109]),
    ("hotel stay Lisbon nights", [110]),
    ("Creative Cloud subscription renewal", [111]),
    ("Mitgliedschaft Fitnessstudio gekündigt", [112]),
]
