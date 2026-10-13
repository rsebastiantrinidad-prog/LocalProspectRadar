from gmaps_scraper.pipeline.deduplicator import (
    Deduplicator,
    extract_place_key,
    make_lead_id,
    normalize_phone,
    normalize_text,
)

HREF = "https://www.google.com/maps/place/Dental+Palermo/data=!4m7!3m6!1s0x95bcb5f3:0xABC123!8m2!3d-34.58!4d-58.42?authuser=0"


def test_normalize_phone_variants_match():
    assert normalize_phone("+54 9 11 1234-5678") == normalize_phone("011 1234-5678") == "1112345678"
    assert normalize_phone("123") is None
    assert normalize_phone(None) is None


def test_normalize_text_strips_accents_and_symbols():
    assert normalize_text("  Odontología  Palermo S.A. ") == "odontologia palermo s a"


def test_extract_place_key():
    assert extract_place_key(HREF) == "0x95bcb5f3:0xabc123"
    assert extract_place_key(None) is None


def test_lead_id_is_stable():
    a = make_lead_id("Dental Palermo", "011 1234-5678", -34.58, -58.42)
    b = make_lead_id("DENTAL palermo", "+54 9 11 1234-5678", -34.580001, -58.420001)
    assert a == b
    assert len(a) == 64


def test_duplicate_detection():
    dedup = Deduplicator()
    first = {"id": "1", "name": "Dental Palermo", "phone": "011 1234-5678", "address": "Av. Santa Fe 1234",
             "latitude": -34.58, "longitude": -58.42, "maps_url": HREF}
    assert dedup.duplicate_reason(first) is None
    dedup.add(first)

    assert dedup.duplicate_reason(first) == "id"
    assert dedup.has_place(HREF)
    assert dedup.duplicate_reason({"id": "2", "name": "Otro", "phone": "+54 9 11 1234-5678"}) == "phone"
    assert dedup.duplicate_reason({"id": "3", "name": "dental palermo", "address": "Av Santa Fe 1234"}) == "name"
    assert dedup.duplicate_reason({"id": "4", "name": "Dental Palermo", "address": "Otra 1"}) is None
