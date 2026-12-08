#!/usr/bin/env python3
"""Independent validator for a mined rule library.

Hard checks (exit code 1 on failure):
  - the files parse with the runtime grammar (`## § <L> — title`,
    `### <L><n> — title`, `WHEN:`, `GATE:`)
  - section letters within A-H; rule IDs unique across both files; a section
    letter used in both files has the same title in both
  - every question-shape (`nl`) rule has a WHEN line; gates are always/schema/nl
  - generality: no node label, relationship type or property name of the train
    graphs, and (with --train-json) no entity name quoted in a train gold query
Soft warnings: rule-count budget (12-22), gate inside core_rules.md, body length.

    python rule_mining/validate_rules.py rules/ --train-json <cypherbench>/train.json
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cypherguard.rules import RULE_FILES, parse_rule_file  # noqa: E402

_SECTION_RE = re.compile(r"^##\s+§\s+([A-Z])\s+—\s+(.*\S)\s*$")

FORBIDDEN = [
    "ArtMovement", "Award", "Club", "ConservationStatus", "Genre", "Habitat",
    "League", "Museum", "Painting", "Player", "Position", "Sculpture",
    "Taxon", "TaxonRank", "Terrorist", "TerroristAttack", "Venue", "Weapon",
    "associatedWith", "createdBy", "displayedAt", "employs", "feedsOn",
    "hasConservationStatus", "hasGenre", "hasHomeVenue", "hasParent",
    "hasRank", "inhabits", "occursIn", "partOfLeague", "perpetratedBy",
    "playsFor", "playsPosition", "receivesAward",
    "avg_gestation_period_days", "country_of_citizenship", "country_of_origin",
    "creation_year", "date_of_birth", "date_of_death", "diel_cycle",
    "end_year", "footedness", "head_coach", "height_cm", "inception_year",
    "longest_lifespan_years", "mass_kg", "nicknames", "number_of_deaths",
    "number_of_injuries", "schools_attended", "sport_number", "start_year",
    "taxon_name",
]
# Not policed because they are ordinary English words in prose:
# Person, Country, Target, targets, country, date, year, gender, locations, owners, place_of_birth


def entity_literals(train_json: Path):
    lits = set()
    for r in json.loads(train_json.read_text(encoding="utf-8")):
        for m in re.finditer(r"\{name:\s*'((?:\\.|[^'\\])*)'", r["gold_cypher"]):
            if len(m.group(1)) >= 4:
                lits.add(m.group(1))
    return lits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rules_dir", type=Path)
    ap.add_argument("--train-json", type=Path, default=None,
                    help="CypherBench train.json, for the entity-name check")
    args = ap.parse_args()

    errors, warns = [], []
    all_rules, all_sections = {}, {}
    corpus = ""
    for fname, default_gate in RULE_FILES:
        path = args.rules_dir / fname
        if not path.exists():
            errors.append(f"missing {fname}")
            continue
        text = path.read_text(encoding="utf-8")
        corpus += text
        rules = parse_rule_file(text, default_gate)
        if not rules:
            errors.append(f"{fname}: parsed 0 rules")
        for line in text.splitlines():
            m = _SECTION_RE.match(line)
            if not m:
                continue
            letter, title = m.group(1), m.group(2).strip()
            if letter in all_sections and all_sections[letter] != title:
                errors.append(f"section § {letter} title differs across files")
            all_sections.setdefault(letter, title)
            if letter > "H":
                errors.append(f"section letter {letter} outside A-H")
        for rid, r in rules.items():
            if rid in all_rules:
                errors.append(f"duplicate rule id {rid} across files")
            if not re.fullmatch(r"[A-H][0-9]+", rid):
                errors.append(f"rule id {rid} outside [A-H][0-9]+")
            if r["section_letter"] is None:
                errors.append(f"rule {rid} appears before any section header")
            if r["gate"] not in ("always", "schema", "nl"):
                errors.append(f"rule {rid}: invalid gate {r['gate']!r}")
            if r["gate"] == "nl" and not r["when"]:
                errors.append(f"rule {rid}: nl rule without WHEN line")
            if not r["body"].strip():
                errors.append(f"rule {rid}: empty body")
            if fname == "core_rules.md" and r["gate"] != "always":
                warns.append(f"rule {rid}: gate {r['gate']} inside core_rules.md")
            if len(r["body"].split()) > 260:
                warns.append(f"rule {rid}: body has {len(r['body'].split())} words (>260)")
        all_rules.update(rules)

    for tok in FORBIDDEN:
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])", corpus):
            errors.append(f"train-schema token in rules: {tok}")
    if args.train_json:
        for v in sorted(v for v in entity_literals(args.train_json) if v in corpus)[:10]:
            errors.append(f"entity name from train golds in rules: {v!r}")
    else:
        warns.append("entity-name check skipped (pass --train-json)")

    if not 12 <= len(all_rules) <= 22:
        warns.append(f"{len(all_rules)} rules, outside the budget 12-22")
    gates = {}
    for r in all_rules.values():
        gates[r["gate"]] = gates.get(r["gate"], 0) + 1
    print(f"rules: {len(all_rules)}, gates={gates}, sections={dict(sorted(all_sections.items()))}")
    for w in warns:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print("RESULT:", "FAIL" if errors else "PASS")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
