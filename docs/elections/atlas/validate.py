#!/usr/bin/env python3
"""
Cross-country Political Atlas CI Validator (v3.1)
Usage: python validate.py US
Checks:
  1. Required data files exist & valid JSON/CSV syntax
  2. Every source_id referenced across all files exists in sources.json
  3. Every party_id referenced in results.csv / govts.json / swings.csv / factions.json exists in parties.json
  4. In results.csv, for EVERY (election_id, chamber), sum(seats) == chamber_total
  5. Every faction.parents[].from_id resolves to a valid root or faction ID
  6. swings.csv has continuous 4-year coverage (for US: 42 midterms 1862-2026) and accurate pct_change
  7. No L4 latest-cycle leakage in eras.json anchors
  8. No local absolute paths (file:///D:/ or file:///C:/) in Markdown files
"""

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ATLAS_DIR = Path(__file__).resolve().parent


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def validate_country(iso: str) -> int:
    data_dir = ATLAS_DIR / "data" / iso
    errors = []
    warnings = []

    required = [
        "country.json",
        "sources.json",
        "parties.json",
        "results.csv",
        "govts.json",
        "swings.csv",
        "eras.json",
        "events.json",
        "factions.json",
        "shifts.json",
    ]
    for fn in required:
        if not (data_dir / fn).exists():
            errors.append(f"Missing required data file: data/{iso}/{fn}")
    if errors:
        for e in errors:
            print(f"[FAIL] {e}")
        return 1

    # Check obsolete wide table removed
    if (data_dir / "elections.csv").exists():
        errors.append(f"Obsolete wide-table data/{iso}/elections.csv still exists; use universal long-table results.csv.")

    country = load_json(data_dir / "country.json")
    sources = load_json(data_dir / "sources.json")
    parties = load_json(data_dir / "parties.json")
    govts = load_json(data_dir / "govts.json")
    eras = load_json(data_dir / "eras.json")
    events = load_json(data_dir / "events.json")
    factions_data = load_json(data_dir / "factions.json")
    shifts = load_json(data_dir / "shifts.json")

    source_ids = {s["id"] for s in sources}
    source_tiers = {s["id"]: s["tier"] for s in sources}
    party_ids = {p["id"] for p in parties}

    def check_sources(ids, ctx, forbid_t3=False):
        if not ids:
            errors.append(f"{ctx}: missing source_ids")
            return
        for sid in ids:
            if sid not in source_ids:
                errors.append(f"{ctx}: unknown source_id '{sid}'")
            elif forbid_t3 and source_tiers.get(sid) == "T3":
                errors.append(f"{ctx}: T3 source '{sid}' forbidden in L0-L2 data")

    # 1. Validate country.json source refs
    check_sources(country.get("budget_actuals", {}).get("source_ids", []), "country.budget_actuals", forbid_t3=True)
    if "midterm_2026_summary" in country:
        check_sources(country["midterm_2026_summary"].get("source_ids", []), "country.midterm_2026_summary", forbid_t3=True)

    # 2. Validate results.csv long-table sums & FKs
    chamber_sums = defaultdict(int)
    chamber_totals = {}
    election_ids_in_results = set()
    with (data_dir / "results.csv").open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required_cols = {"election_id", "year", "date", "type", "cycle_label", "chamber", "party_id", "seats", "chamber_total", "vote_pct", "source_id"}
        if set(reader.fieldnames or []) != required_cols:
            errors.append(f"results.csv columns mismatch: got {reader.fieldnames}")
        for idx, row in enumerate(reader, start=2):
            eid = row["election_id"]
            ch = row["chamber"]
            pid = row["party_id"]
            sid = row["source_id"]
            seats = int(row["seats"])
            total = int(row["chamber_total"])
            election_ids_in_results.add(eid)
            if pid not in party_ids:
                errors.append(f"results.csv:{idx}: unknown party_id '{pid}'")
            if sid not in source_ids:
                errors.append(f"results.csv:{idx}: unknown source_id '{sid}'")
            elif source_tiers.get(sid) == "T3":
                errors.append(f"results.csv:{idx}: T3 source '{sid}' forbidden in results.csv")
            key = (eid, ch)
            chamber_sums[key] += seats
            if key in chamber_totals and chamber_totals[key] != total:
                errors.append(f"results.csv:{idx}: inconsistent chamber_total for {key}")
            chamber_totals[key] = total

    for key, s in chamber_sums.items():
        if s != chamber_totals[key]:
            errors.append(f"results.csv: sum of seats for {key} is {s}, expected chamber_total={chamber_totals[key]}")

    # 3. Validate govts.json
    govt_eids = set()
    for g in govts:
        eid = g["election_id"]
        govt_eids.add(eid)
        if g["head_party_id"] not in party_ids:
            errors.append(f"govts.json ({eid}): unknown head_party_id '{g['head_party_id']}'")
        for cpid in g.get("coalition_party_ids", []):
            if cpid not in party_ids:
                errors.append(f"govts.json ({eid}): unknown coalition party_id '{cpid}'")
        check_sources([g.get("source_id")], f"govts.json ({eid})", forbid_t3=True)
    missing_govts = election_ids_in_results - govt_eids
    if missing_govts:
        errors.append(f"govts.json missing entries for elections: {sorted(missing_govts)}")

    # 4. Validate swings.csv
    swing_years = []
    with (data_dir / "swings.csv").open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            yr = int(row["year"])
            swing_years.append(yr)
            pid = row["incumbent_party_id"]
            if pid not in party_ids:
                errors.append(f"swings.csv:{idx}: unknown incumbent_party_id '{pid}'")
            check_sources([row["source_id"]], f"swings.csv:{idx}", forbid_t3=True)
            sc = int(row["seat_change"])
            ct = int(row["chamber_total"])
            pct = float(row["pct_change"])
            expected_pct = round(sc / ct * 100.0, 2)
            if abs(pct - expected_pct) > 0.06:
                errors.append(f"swings.csv:{idx} ({yr}): pct_change={pct}, expected {expected_pct}")
    if iso == "US":
        expected_us_years = list(range(1862, 2027, 4))
        if swing_years != expected_us_years:
            errors.append(f"swings.csv US midterm years mismatch: got {len(swing_years)}, expected 42 (1862-2026 step 4)")

    # 5. Validate eras.json (and check no L4 latest-year leakage in anchors)
    latest_year = str(country.get("latest_slice", {}).get("election_id", "")).split("-")[1] if "-" in country.get("latest_slice", {}).get("election_id", "") else ""
    for era in eras:
        check_sources(era.get("source_ids", []), f"eras.json ({era['id']})", forbid_t3=True)
        for anc in era.get("anchors", []):
            if latest_year and latest_year in anc:
                errors.append(f"eras.json ({era['id']}): L4 leakage — latest cycle '{latest_year}' found in era anchor '{anc}'")

    # 6. Validate events.json (strictly T1!)
    for card in events.get("realignment_cards", []):
        for req_field in ("trigger", "who_flipped", "rule_changed", "legacy"):
            if not card.get(req_field):
                errors.append(f"events.json card {card.get('id')}: missing {req_field}")
        check_sources(card.get("source_ids", []), f"events.json card {card.get('id')}", forbid_t3=True)
    for m in events.get("institutional_milestones", []):
        check_sources(m.get("source_ids", []), f"events.json milestone {m.get('year')} {m.get('event')}", forbid_t3=True)

    # 7. Validate factions.json structured ID-linked parents
    root_ids = {r["id"] for r in factions_data.get("roots", [])}
    fac_ids = {f["id"] for f in factions_data.get("factions", [])}
    valid_parent_ids = root_ids | fac_ids
    for fac in factions_data.get("factions", []):
        if fac.get("party_id") not in party_ids:
            errors.append(f"factions.json ({fac['id']}): unknown party_id '{fac.get('party_id')}'")
        check_sources(fac.get("source_ids", []), f"factions.json ({fac['id']})", forbid_t3=False)
        parents = fac.get("parents", [])
        if not parents:
            errors.append(f"factions.json ({fac['id']}): empty parents list")
        for p in parents:
            if not isinstance(p, dict) or "from_id" not in p:
                errors.append(f"factions.json ({fac['id']}): parent must be structured object with from_id")
            elif p["from_id"] not in valid_parent_ids:
                errors.append(f"factions.json ({fac['id']}): unresolved parent from_id '{p['from_id']}'")

    # 8. Validate shifts.json
    for sh in shifts:
        check_sources(sh.get("source_ids", []), f"shifts.json ({sh['id']})", forbid_t3=True)
        if len(sh.get("points", [])) < 3:
            errors.append(f"shifts.json ({sh['id']}): fewer than 3 data points")

    # 9. Check Markdown files for forbidden local absolute paths (file:///D:/ or file:///C:/)
    md_files = list((ATLAS_DIR / iso).glob("*.md")) + list((ATLAS_DIR / "slices").glob(f"{iso}-*.md")) + list(ATLAS_DIR.glob("01-*.md"))
    abs_link_re = re.compile(r"file:///[A-Za-z]:/", re.IGNORECASE)
    for md in md_files:
        txt = md.read_text(encoding="utf-8")
        if abs_link_re.search(txt):
            errors.append(f"{md.relative_to(ATLAS_DIR)}: contains non-portable local file:/// path")

    print(f"=== Atlas CI Validation ({iso}) ===")
    print(f"  Elections in results.csv : {len(election_ids_in_results)} ({len(chamber_sums)} chamber records)")
    print(f"  Midterm swings           : {len(swing_years)}")
    print(f"  Party systems (eras)     : {len(eras)}")
    print(f"  Realignment cards        : {len(events.get('realignment_cards', []))}")
    print(f"  Institutional milestones : {len(events.get('institutional_milestones', []))}")
    print(f"  Factions / Roots         : {len(fac_ids)} / {len(root_ids)}")
    print(f"  Voter shift lines        : {len(shifts)}")
    print(f"  Registered sources       : {len(sources)}")

    if warnings:
        for w in warnings:
            print(f"[WARN] {w}")
    if errors:
        for e in errors:
            print(f"[FAIL] {e}")
        print(f"RESULT: FAILED ({len(errors)} errors)")
        return 1
    print("RESULT: ALL CHECKS PASSED (0 errors)")
    return 0


if __name__ == "__main__":
    iso_arg = sys.argv[1] if len(sys.argv) > 1 else "US"
    sys.exit(validate_country(iso_arg))
