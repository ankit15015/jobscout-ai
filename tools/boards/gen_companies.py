"""Build backend/app/jobs/companies.py from the verified board checks + the existing lists."""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
TARGET = Path(sys.argv[1])
ns: dict = {}
exec(TARGET.read_text(encoding="utf-8"), ns)
old = {"greenhouse": ns["GREENHOUSE"], "lever": ns["LEVER"], "ashby": ns["ASHBY"],
       "workable": ns.get("WORKABLE", []), "recruitee": ns.get("RECRUITEE", []),
       "smartrecruiters": ns.get("SMARTRECRUITERS", [])}
names: dict = dict(ns["NAMES"])

found = []
for f in sorted(p.name for p in HERE.glob("boards*.json")):
    p = HERE / f
    if p.exists():
        found += json.loads(p.read_text())

# Boards that answered but belong to a different organisation than the name suggests, are
# sandboxes, or are too ambiguous to label (checked by hand against the name each API returned).
DROP = {("greenhouse", "disney"), ("greenhouse", "tcs"), ("greenhouse", "remote"), ("greenhouse", "wise"),
        ("greenhouse", "porter"), ("lever", "porter"), ("recruitee", "bamboohr"), ("recruitee", "easypost"),
        ("recruitee", "personio"), ("recruitee", "gong"), ("smartrecruiters", "gong"),
        ("smartrecruiters", "together"), ("ashby", "circle"), ("ashby", "bounce"), ("ashby", "navi"),
        ("workable", "huggingface-test")}
MIN_JOBS = {"smartrecruiters": 5}
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())

best: dict[str, dict] = {}
for b in found:
    key = norm(b["slug"])
    if (b["ats"], b["slug"].lower()) in DROP or b["jobs"] < MIN_JOBS.get(b["ats"], 1):
        continue
    # A board found by guessing a company NAME as a slug may belong to a different company.
    # Where the career system reports the company name, keep the board only if the names agree.
    if b.get("origin") == "yc" and b.get("name") and b.get("expect"):
        a, e = norm(b["name"]), norm(b["expect"])
        if not (a.startswith(e) or e.startswith(a)):
            continue
    if any(key == norm(s) for lst in old.values() for s in lst):
        continue  # already listed (keep the existing, hand-verified entry)
    cur = best.get(key)
    if not cur or b["jobs"] > cur["jobs"] or (b["jobs"] == cur["jobs"] and b["slug"] != b["slug"].lower()):
        best[key] = b

lists = {k: list(v) for k, v in old.items()}
for b in best.values():
    lists[b["ats"]].append(b["slug"])
    api = re.sub(r"\s+", " ", b["name"]).strip()
    api = re.sub(r"(,? (Inc\.?|LLC|Ltd\.?|Careers|Job Board|Corporation|Technologies LLC|Financial, Inc))+$", "", api).strip()
    if api and norm(api) != norm(b["slug"]):
        names.setdefault(b["slug"], api)

MANUAL = {"tripactions": "Navan", "consensys": "Consensys", "1password": "1Password", "okx": "OKX",
          "cbinsights": "CB Insights", "epicgames": "Epic Games", "riotgames": "Riot Games", "rocketlab": "Rocket Lab",
          "grafanalabs": "Grafana Labs", "khanacademy": "Khan Academy", "modernhealth": "Modern Health",
          "snorkelai": "Snorkel AI", "stabilityai": "Stability AI", "lyrahealth": "Lyra Health", "pocketfm": "Pocket FM",
          "sonarsource": "SonarSource", "angellist": "AngelList", "gopuff": "Gopuff", "15five": "15Five",
          "influxdata": "InfluxData", "getyourguide": "GetYourGuide", "clickhouse": "ClickHouse", "clickup": "ClickUp",
          "uipath": "UiPath", "truelayer": "TrueLayer", "fullstory": "FullStory", "thoughtworks": "Thoughtworks",
          "inmobi": "InMobi", "jfrog": "JFrog", "jetbrains": "JetBrains", "circleci": "CircleCI", "gocardless": "GoCardless",
          "sumup": "SumUp", "pandadoc": "PandaDoc", "opentable": "OpenTable", "fourkites": "FourKites", "spacex": "SpaceX",
          "n26": "N26", "cultureamp": "Culture Amp", "contentsquare": "Contentsquare", "abbvie": "AbbVie",
          "abhibus": "AbhiBus", "ixigo": "ixigo", "yugabyte": "Yugabyte", "wikimedia": "Wikimedia Foundation",
          "oscar": "Oscar Health", "relativity": "Relativity Space", "intercom": "Intercom", "calm": "Calm",
          "ro": "Ro", "zeta": "Zeta", "dozee": "Dozee", "tekion": "Tekion", "atlan": "Atlan", "zenoti": "Zenoti",
          "netskope": "Netskope", "five9": "Five9", "project44": "project44", "wise": "Wise"}
for k, v in MANUAL.items():
    if any(k == s.lower() for lst in lists.values() for s in lst):
        key = next(s for lst in lists.values() for s in lst if s.lower() == k)
        names[key] = v


def block(var: str, items: list[str]) -> str:
    items = sorted(dict.fromkeys(items), key=str.lower)
    rows, row = [], "   "
    for s in items:
        piece = f' "{s}",'
        if len(row) + len(piece) > 108:
            rows.append(row); row = "   "
        row += piece
    if row.strip():
        rows.append(row)
    return f"{var} = [\n" + "\n".join(rows) + "\n]\n"


total = sum(len(set(v)) for v in lists.values())
out = f'''"""Company career boards scanned on every search ({total} employers, each verified live Dec 2026).

Every entry answered with open jobs on that career system's public feed when it was added.
Add a company: find its careers page URL and add the slug to the right list:
  greenhouse:      boards.greenhouse.io/<slug>        lever:     jobs.lever.co/<slug>
  ashby:           jobs.ashbyhq.com/<slug>            workable:  apply.workable.com/<slug>
  recruitee:       <slug>.recruitee.com               smartrecruiters: jobs.smartrecruiters.com/<slug>
"""

import re

'''
for var, key in (("GREENHOUSE", "greenhouse"), ("LEVER", "lever"), ("ASHBY", "ashby"), ("WORKABLE", "workable"),
                 ("RECRUITEE", "recruitee"), ("SMARTRECRUITERS", "smartrecruiters")):
    out += block(var, lists[key]) + "\n"
out += "# Display names where the slug isn't the brand name.\nNAMES = {\n"
for k in sorted(names, key=str.lower):
    out += f'    "{k}": {json.dumps(names[k], ensure_ascii=False)},\n'
out += '''}


def display_name(slug: str, api_name: str | None = None) -> str:
    """Brand name for a board: our own list first, then the name the career system reports."""
    if slug in NAMES:
        return NAMES[slug]
    if api_name and api_name.strip():
        return api_name.strip()
    # Career-system slugs often carry a numeric suffix ("brillio-2", "Nagarro1"): drop it.
    base = re.sub(r"[-_]?\\d+$", "", slug) or slug
    return base.replace("-", " ").replace("_", " ").title()
'''
TARGET.write_text(out, encoding="utf-8")
print({k: len(set(v)) for k, v in lists.items()}, "total", total)
