#!/usr/bin/env python3
"""Fail when a project page lacks citable JSON-LD or the Key Facts table.

Pull-request check only. Netlify does not run this (the site build command is empty,
and netlify.toml ignores .github/). Run: python3 ops/check-geo.py
"""
from pathlib import Path
import html
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
# Privacy is the PDPA note. Thank-you and 404 are not indexed. Every other page is a project page.
SKIP = {"thank-you/index.html", "404.html", "privacy/index.html"}
REVIEWED = "Written and reviewed by Jack Leow (CEA R074023I), PropNex Realty Pte Ltd (CEA Licence L3008022J)."
JACK_ID = "https://chencharuyishun.sg/#jack"
AGENCY_ID = "https://chencharuyishun.sg/#agency"


def visible(fragment):
    fragment = re.sub(r'<span class="chip[^"]*"[^>]*>(.*?)</span>', r'\1', fragment, flags=re.S)
    fragment = re.sub(r'<[^>]+>', '', fragment)
    return re.sub(r'\s+', ' ', html.unescape(fragment)).strip()


def types_of(node):
    raw = node.get("@type")
    if isinstance(raw, list):
        return set(raw)
    if isinstance(raw, str):
        return {raw}
    return set()


def has_key(node, key):
    if isinstance(node, dict):
        if key in node:
            return True
        return any(has_key(v, key) for v in node.values())
    if isinstance(node, list):
        return any(has_key(v, key) for v in node)
    return False


def project_pages():
    found = []
    root_index = ROOT / "index.html"
    if root_index.exists():
        found.append(root_index)
    for path in sorted(ROOT.glob("*/index.html")):
        rel = str(path.relative_to(ROOT))
        if rel not in SKIP:
            found.append(path)
    return found


def check_page(path):
    errors = []
    text = path.read_text(encoding="utf-8")
    rel = str(path.relative_to(ROOT))

    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if len(blocks) != 1:
        errors.append(f"{rel}: expected one JSON-LD script, found {len(blocks)}")
        return errors
    raw = blocks[0].replace("<\\/", "</")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        errors.append(f"{rel}: JSON-LD does not parse ({exc})")
        return errors
    graph = data.get("@graph")
    if not isinstance(graph, list) or not graph:
        errors.append(f"{rel}: JSON-LD has no @graph")
        return errors

    def nodes(type_name):
        return [n for n in graph if type_name in types_of(n)]

    listings = nodes("RealEstateListing")
    if len(listings) != 1:
        errors.append(f"{rel}: expected one RealEstateListing, found {len(listings)}")
    else:
        if has_key(listings[0], "offers"):
            errors.append(f"{rel}: RealEstateListing includes an offers block")
        if listings[0].get("@id") != "https://chencharuyishun.sg/#listing":
            errors.append(f"{rel}: RealEstateListing @id is not stable")

    faqs = nodes("FAQPage")
    if len(faqs) != 1 or not faqs[0].get("mainEntity"):
        errors.append(f"{rel}: FAQPage is missing or empty")

    agents = nodes("RealEstateAgent")
    if not agents:
        errors.append(f"{rel}: RealEstateAgent is missing")

    jack = next((n for n in graph if n.get("@id") == JACK_ID), None)
    agency = next((n for n in graph if n.get("@id") == AGENCY_ID), None)
    if not jack or jack.get("name") != "Jack Leow" or "RealEstateAgent" not in types_of(jack):
        errors.append(f"{rel}: Jack Leow is not a RealEstateAgent at {JACK_ID}")
    elif jack.get("worksFor", {}).get("@id") != AGENCY_ID or jack.get("parentOrganization", {}).get("@id") != AGENCY_ID:
        errors.append(f"{rel}: Jack Leow is not linked to PropNex")
    if jack and ("telephone" in jack or "email" in jack):
        errors.append(f"{rel}: Jack's schema includes a telephone or email")
    if not agency or "RealEstateAgent" not in types_of(agency) or agency.get("name") != "PropNex Realty Pte Ltd":
        errors.append(f"{rel}: PropNex RealEstateAgent is missing")

    pages = nodes("WebPage")
    if len(pages) != 1:
        errors.append(f"{rel}: expected one WebPage, found {len(pages)}")
    else:
        page = pages[0]
        for role in ("author", "reviewedBy"):
            ref = page.get(role)
            if not isinstance(ref, dict) or ref.get("@id") != JACK_ID or ref.get("name") != "Jack Leow":
                errors.append(f"{rel}: WebPage {role} does not name Jack Leow")
        pub = page.get("publisher")
        if not isinstance(pub, dict) or pub.get("@id") != AGENCY_ID or pub.get("name") != "PropNex Realty Pte Ltd":
            errors.append(f"{rel}: WebPage publisher is not PropNex Realty Pte Ltd")
        meta = re.search(r'<meta property="article:modified_time" content="([^"]+)"', text)
        if not meta or page.get("dateModified") != meta.group(1):
            errors.append(f"{rel}: dateModified is not the page's article:modified_time")

    if "R074023I" not in raw or "L3008022J" not in raw:
        errors.append(f"{rel}: JSON-LD is missing R074023I or L3008022J")
    if "jackleowtc@propnex.com" in raw or "8062 1538" in raw or "80621538" in raw:
        errors.append(f"{rel}: JSON-LD includes Jack's email or mobile")

    main_match = re.search(r'<main\b[^>]*>(.*)</main>', text, re.S)
    if not main_match:
        errors.append(f"{rel}: no <main>")
        return errors
    main = main_match.group(1)
    if main.count("Key Facts at a Glance") != 1:
        errors.append(f"{rel}: expected one Key Facts at a Glance caption")
    if text.count(REVIEWED) != 1:
        errors.append(f"{rel}: reviewed-by line is missing or repeated")

    tables = list(re.finditer(r'<table\b[^>]*>(.*?)</table>', main, re.S))
    glance = [m for m in tables if "Key Facts at a Glance" in m.group(1)]
    if len(glance) != 1:
        errors.append(f"{rel}: expected one Key Facts table, found {len(glance)}")
        return errors
    table = glance[0]
    if table.start() / len(main) > 0.20:
        pct = round(100 * table.start() / len(main), 1)
        errors.append(f"{rel}: Key Facts table starts at {pct}% of <main>, past the top 20%")
    inner = table.group(1)
    if re.search(r'<img\b|<svg\b|<picture\b', inner, re.I):
        errors.append(f"{rel}: Key Facts table contains an image")
    rows = re.findall(r'<tr\b[^>]*>(.*?)</tr>', inner, re.S)
    if not rows or len(rows) > 6:
        errors.append(f"{rel}: Key Facts table has {len(rows)} rows; the maximum is 6")
    table_facts = {}
    for row in rows:
        th = re.search(r'<th\b[^>]*>(.*?)</th>', row, re.S)
        td = re.search(r'<td\b[^>]*>(.*?)</td>', row, re.S)
        if not th or not td or 'scope="row"' not in th.group(0):
            errors.append(f"{rel}: a Key Facts row is missing th scope=\"row\" or td")
            continue
        table_facts[visible(th.group(1))] = visible(td.group(1))

    if listings:
        listed = {}
        for prop in listings[0].get("additionalProperty") or []:
            if prop.get("@type") != "PropertyValue" or "name" not in prop or "value" not in prop:
                errors.append(f"{rel}: RealEstateListing additionalProperty is not a named PropertyValue")
                continue
            listed[prop["name"]] = prop["value"]
        if listed != table_facts:
            errors.append(f"{rel}: Key Facts table and RealEstateListing values differ")

    if faqs:
        answers = []
        for q in faqs[0].get("mainEntity") or []:
            ans = ((q.get("acceptedAnswer") or {}).get("text"))
            answers.append(ans)
        for name, value in table_facts.items():
            if value not in answers:
                errors.append(f"{rel}: FAQ answer does not match the {name} row")
    return errors


def check_utility(path):
    """404, privacy and thank-you keep the identity graph and do not carry a listing."""
    errors = []
    text = path.read_text(encoding="utf-8")
    rel = str(path.relative_to(ROOT))
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if len(blocks) != 1:
        errors.append(f"{rel}: expected one JSON-LD script, found {len(blocks)}")
        return errors
    raw = blocks[0].replace("<\\/", "</")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        errors.append(f"{rel}: JSON-LD does not parse ({exc})")
        return errors
    graph = data.get("@graph") or []
    if any("RealEstateListing" in types_of(n) for n in graph):
        errors.append(f"{rel}: utility page still has a RealEstateListing")
    if "Key Facts at a Glance" in text:
        errors.append(f"{rel}: utility page has a Key Facts table")
    if not any(n.get("@id") == JACK_ID and "RealEstateAgent" in types_of(n) for n in graph):
        errors.append(f"{rel}: Jack Leow identity schema is missing")
    if not any(n.get("@id") == AGENCY_ID and "RealEstateAgent" in types_of(n) for n in graph):
        errors.append(f"{rel}: PropNex identity schema is missing")
    if "R074023I" not in raw or "L3008022J" not in raw:
        errors.append(f"{rel}: identity schema is missing R074023I or L3008022J")
    return errors


def main():
    pages = project_pages()
    if not pages:
        print("No project pages found")
        return 1
    failed = []
    for path in pages:
        failed.extend(check_page(path))
    utility = [ROOT / rel for rel in ("404.html", "privacy/index.html", "thank-you/index.html")]
    for path in utility:
        failed.extend(check_utility(path))
    if failed:
        for line in failed:
            print(line)
        print(f"{len(failed)} problem(s) on {len(pages)} project page(s) and {len(utility)} utility page(s).")
        return 1
    print(f"Checked {len(pages)} project page(s) and {len(utility)} utility page(s): JSON-LD and Key Facts table pass.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
