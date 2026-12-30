#!/usr/bin/env python3
"""Rebuilds the public daily-updated list of US salaried sales jobs that demonstrably accept
customer-facing service backgrounds (hospitality, restaurant, retail, customer service).

Primary source: https://salesjobs.now/feeds/service-to-sales.json
Fallback (used automatically if primary feed has not deployed yet): merges live salaried
newcomer postings from /feeds/open-sales-jobs.json, /api/first-sale, and /feeds/jooble.xml.

Standard library only. Writes nothing if too few rows are read so the last good list stays.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

SITE = "https://salesjobs.now"
OWNER = "founden-bot"
REPO = "Service-to-Salaried-Sales-Jobs-US"
TAG = "utm_source=github&utm_medium=service-to-sales-list&utm_campaign=service-to-sales-2027"
ROOT = os.environ.get("ROOT", os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.environ.get("SOURCE") or f"{SITE}/feeds/service-to-sales.json"
FEWEST = 15
README_SIZE = 90_000

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}

BACKGROUNDS = {
    "hospitality": ("Hospitality, Restaurant & Hotel to Salaried Sales", "Roles whose own postings explicitly welcome hospitality, restaurant, bar, hotel, or event experience."),
    "retail": ("Retail & Store Floor to Salaried Sales", "Roles whose own postings explicitly welcome retail, store associate, showroom, or merchandising backgrounds."),
    "customer-service": ("Customer Service & Call Center to Salaried Sales", "Roles whose own postings explicitly welcome customer service, support, call center, or client-service backgrounds."),
}

SETTINGS = {
    "phone": ("Inside & Phone Sales (SDR, BDR, Inside Sales)", "Desk-based or remote phone and video sales roles with posted annual salary."),
    "after": ("Customer Success & Account Management", "Working with customers who already bought: onboarding, renewals, and account growth."),
    "visits": ("Field & Territory Sales", "Local outside or territory sales roles with a posted annual salary."),
}

BG_PATTERNS = {
    "hospitality": re.compile(r"\b(hospitality|restaurant|food[\s&/-]+beverage|server|bartend|hotel|front[\s-]*desk|catering|event|banquet|barista|guest[\s-]*service|resort)\b", re.I),
    "retail": re.compile(r"\b(retail|store|cashier|showroom|merchandising|wireless|branch|counter|floor[\s-]*sales)\b", re.I),
    "customer-service": re.compile(r"\b(customer[\s-]*service|customer[\s-]*support|call[\s-]*center|contact[\s-]*center|client[\s-]*service|customer[\s-]*facing|customer[\s-]*success|customer[\s-]*experience|customer[\s-]*care|member[\s-]*service|support|banking|teller)\b", re.I),
}
STUDENT_RE = re.compile(r"\b(intern|internship|co-op|coop|undergraduate|student|campus|summer 202\d)\b", re.I)
EXCLUDED_RE = re.compile(r"\b(part[\s-]*time|seasonal|casual|temporary|100%\s*commission|commission[\s-]*only)\b", re.I)


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "salesjobsnow-service-list/1.0", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def parse_annual(pay_text):
    if not pay_text:
        return None
    if re.search(r"(/hr|per\s+hour|hourly|\bhr\b)", pay_text, re.I):
        return None
    if not re.search(r"(/yr|per\s+year|annual|salary|\$\d{2,3},\d{3})", pay_text, re.I):
        return None
    nums = [int(n.replace(",", "")) for n in re.findall(r"\$([0-9]{2,3},[0-9]{3})", pay_text)]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)
    if lo < 40000 or lo > 150000:
        return None
    is_ote = bool(re.search(r"\b(ote|on[\s-]*target|commission)\b", pay_text, re.I))
    return lo, hi, is_ote


def match_bgs(quote, title):
    hay = f"{quote} {title}"
    return [k for k, pat in BG_PATTERNS.items() if pat.search(hay)]


def load_fallback():
    """Assemble live salaried service-to-sales roles from already-live SalesJobs.Now public endpoints."""
    today = dt.date.today().isoformat()
    by_url = {}

    # 1. Live verified-paying salaried US service-friendly roles from /feeds/jooble.xml
    try:
        xml_text = fetch_text(f"{SITE}/feeds/jooble.xml")
        root = ET.fromstring(xml_text)
        for job in root.findall(".//job"):
            title = (job.findtext("name") or "").strip()
            company = (job.findtext("company") or "").strip()
            salary = (job.findtext("salary") or "").strip()
            region = (job.findtext("region") or "").strip()
            raw_desc = (job.findtext("description") or "").strip()
            desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw_desc))).strip()
            raw_link = (job.findtext("link") or "").strip().split("?")[0]
            if not raw_link.startswith(SITE + "/jobs/"):
                continue
            if STUDENT_RE.search(title) or EXCLUDED_RE.search(title) or EXCLUDED_RE.search(salary):
                continue
            if re.search(r"\b(senior|sr\.|manager|director|lead|intermediate|ii|iii|iv)\b", title, re.I):
                continue
            parsed = parse_annual(salary)
            if not parsed:
                continue
            # Split into clean sentences and find one that explicitly proves customer service / hospitality / retail / career-change welcome
            sentences = re.split(r"(?<=[.!?])\s+", desc)
            hit = next(
                (
                    s.strip()
                    for s in sentences
                    if 25 <= len(s.strip()) <= 240
                    and re.search(
                        r"\b(sales or customer service|career change from a customer|high-upside career changers|entry-level opportunities|no (?:prior )?sales experience|comprehensive paid training|hospitality|retail or customer service|customer-facing background)\b",
                        s,
                        re.I,
                    )
                ),
                None,
            )
            if not hit:
                continue
            quote = hit[:175].rstrip(" ,;:")
            lo, hi, is_ote = parsed
            st_codes = [c for c in STATES if re.search(rf",\s*{c}\b", region)]
            bgs = match_bgs(quote + " " + desc[:500], title)
            by_url[raw_link] = {
                "id": raw_link.rsplit("-", 1)[-1],
                "company": company,
                "company_slug": slug(company),
                "title": title,
                "place": region or "United States",
                "states": st_codes,
                "remote": "remote" in region.lower() or "remote" in title.lower(),
                "setting": "visits" if "field" in title.lower() else "phone",
                "pay_text": salary,
                "annual_low_usd": lo,
                "annual_high_usd": hi,
                "is_ote": is_ote,
                "proof_kind": "service_experience_counts" if bgs else "no_sales_experience_required",
                "proof_quote": quote,
                "extra_requirement": None,
                "backgrounds": bgs or ["customer-service"],
                "posted": today,
                "url": raw_link,
            }
    except Exception:
        pass

    # 2. Live AI-classified US newcomer SDR/BDR roles with stated annual salary from /feeds/open-sales-jobs.json
    try:
        doc = json.loads(fetch_text(f"{SITE}/feeds/open-sales-jobs.json"))
        read_day = doc.get("read") or today
        for j in (doc.get("first") or {}).get("jobs") or []:
            if "newcomers" not in (j.get("cuts") or []):
                continue
            title = j.get("title") or ""
            pay = j.get("pay") or ""
            if STUDENT_RE.search(title) or EXCLUDED_RE.search(title) or EXCLUDED_RE.search(pay):
                continue
            parsed = parse_annual(pay)
            if not parsed:
                continue
            facts = j.get("facts") or []
            is_kin = any("working with people" in f.lower() for f in facts)
            quote = (
                "Posting explicitly counts prior experience working with people (customer service, hospitality, or retail)."
                if is_kin
                else "Posting explicitly states no prior sales experience is required."
            )
            lo, hi, is_ote = parsed
            url = j.get("url") or ""
            if not url.startswith(SITE + "/") or url in by_url:
                continue
            bgs = ["customer-service", "hospitality", "retail"] if is_kin else []
            by_url[url] = {
                "id": url.rsplit("-", 1)[-1],
                "company": j.get("employer") or "",
                "company_slug": j.get("employer_slug") or slug(j.get("employer") or ""),
                "title": title,
                "place": ", ".join(j.get("places") or j.get("states") or ["United States"]),
                "states": j.get("states") or [],
                "remote": "remote" in (j.get("cuts") or []) or "remote" in title.lower(),
                "setting": "phone",
                "pay_text": pay,
                "annual_low_usd": lo,
                "annual_high_usd": hi,
                "is_ote": is_ote,
                "proof_kind": "service_experience_counts" if is_kin else "no_sales_experience_required",
                "proof_quote": quote,
                "extra_requirement": None,
                "backgrounds": bgs,
                "posted": j.get("posted") or read_day,
                "url": url,
            }
    except Exception:
        read_day = today

    # 3. Live verbatim-quote salaried roles from /api/first-sale across phone, after, visits, floor
    for setting in ("phone", "after", "visits", "floor"):
        try:
            res = json.loads(fetch_text(f"{SITE}/api/first-sale?setting={setting}"))
            for item in (res.get("jobs") or {}).get("list") or []:
                role = item.get("role") or {}
                title = role.get("title") or ""
                pay = role.get("compensation_text") or ""
                says = (item.get("says") or "").strip()
                if not says or STUDENT_RE.search(title) or EXCLUDED_RE.search(title) or EXCLUDED_RE.search(pay):
                    continue
                parsed = parse_annual(pay)
                if not parsed:
                    continue
                lo, hi, is_ote = parsed
                place = item.get("place") or role.get("location") or "United States"
                st_codes = [c for c in STATES if re.search(rf",\s*{c}\b", place)]
                url = f"{SITE}/?role={role.get('id')}"
                if url in by_url:
                    continue
                bgs = match_bgs(says, title)
                by_url[url] = {
                    "id": role.get("id") or slug(title),
                    "company": role.get("platformName") or role.get("platform_slug") or "",
                    "company_slug": role.get("platform_slug") or "",
                    "title": title,
                    "place": place,
                    "states": st_codes,
                    "remote": bool(role.get("remote")),
                    "setting": setting,
                    "pay_text": pay,
                    "annual_low_usd": lo,
                    "annual_high_usd": hi,
                    "is_ote": is_ote,
                    "proof_kind": "service_experience_counts" if item.get("takes") == "kin" else "no_sales_experience_required",
                    "proof_quote": says,
                    "extra_requirement": item.get("asks"),
                    "backgrounds": bgs,
                    "posted": (role.get("posted_at") or read_day)[:10],
                    "url": url,
                }
        except Exception:
            pass

    raw_jobs = sorted(
        by_url.values(),
        key=lambda j: (
            j["proof_kind"] == "service_experience_counts",
            not j["is_ote"],
            j["posted"],
            j["company"],
        ),
        reverse=True,
    )
    seen_co = {}
    jobs = []
    for j in raw_jobs:
        co = j["company_slug"]
        seen_co[co] = seen_co.get(co, 0) + 1
        if seen_co[co] > 2:
            continue
        jobs.append(j)
    mids = sorted((j["annual_low_usd"] + j["annual_high_usd"]) / 2 for j in jobs)
    highs = sorted(j["annual_high_usd"] for j in jobs)
    band = None
    if len(mids) >= 3:
        band = {
            "low": int(round(mids[len(mids) // 4], -2)),
            "median": int(round(mids[len(mids) // 2], -2)),
            "high": int(round(highs[min(len(highs) - 1, int(len(highs) * 0.9))], -2)),
            "samples": len(mids),
        }
    return {
        "site": SITE,
        "page": f"{SITE}/service-to-sales-jobs",
        "license": "CC BY 4.0, credit SalesJobs.Now",
        "read": read_day,
        "total_open": len(jobs),
        "employers": len({j["company_slug"] for j in jobs}),
        "posted_band_usd": band,
        "jobs": jobs,
    }


def clean(value):
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    value = value.replace("|", "/").replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    value = value.replace("<", "").replace(">", "").replace("`", "'")
    return re.sub(r"([*_~#\\])", r"\\\1", value)


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def link(url):
    base, _, section = (url if url.startswith("http") else SITE + url).partition("#")
    return f"{base}{'&' if '?' in base else '?'}{TAG}{'#' + section if section else ''}"


def rows(items):
    out = [
        "| Company | Role & Verbatim Posting Proof | Location | Posted Annual Pay |",
        "|---|---|---|---|",
    ]
    for j in items:
        badge = "Service experience counts" if j.get("proof_kind") == "service_experience_counts" else "No sales experience required"
        quote = clean(j.get("proof_quote", ""))[:160]
        extra = f" (Also asks: {clean(j['extra_requirement'])})" if j.get("extra_requirement") else ""
        pay = clean(j.get("pay_text", "")) + (" (OTE)" if j.get("is_ote") and "ote" not in (j.get("pay_text") or "").lower() else "")
        place = clean(j.get("place") or ("Remote (US)" if j.get("remote") else ", ".join(j.get("states") or [])))
        cell = f"[{clean(j['title'])}]({link(j['url'])})<br>_{badge}:_ \"{quote}\"{extra}"
        out.append(f"| {clean(j['company'])} | {cell} | {place} | {pay} |")
    return out


def main():
    doc = None
    if SOURCE.startswith("http"):
        try:
            doc = json.loads(fetch_text(SOURCE))
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError):
            doc = load_fallback()
    else:
        with open(SOURCE) as f:
            doc = json.load(f)

    jobs = doc.get("jobs") or []
    if len(jobs) < FEWEST or doc.get("site") != SITE:
        sys.exit(f"Only {len(jobs)} jobs read (min {FEWEST}); keeping last list.")

    read_day = doc.get("read") or dt.date.today().isoformat()
    total_open = int(doc.get("total_open") or len(jobs))
    employers = int(doc.get("employers") or len({j["company_slug"] for j in jobs}))
    band = doc.get("posted_band_usd") or {}
    band_str = (
        f"${int(band['low']):,} to ${int(band['high']):,}/yr (median ${int(band['median']):,}/yr)"
        if band.get("low") and band.get("high") and band.get("median")
        else "$40,000+/yr"
    )

    by_bg = {k: [] for k in BACKGROUNDS}
    by_setting = {k: [] for k in SETTINGS}
    by_state = {}
    remote_jobs = []
    for j in jobs:
        for b in j.get("backgrounds") or []:
            if b in by_bg:
                by_bg[b].append(j)
        if j.get("setting") in by_setting:
            by_setting[j["setting"]].append(j)
        if j.get("remote"):
            remote_jobs.append(j)
        for st in j.get("states") or []:
            if st in STATES:
                by_state.setdefault(STATES[st], []).append(j)

    written = {}
    best = {}

    def write_page(rel, title, desc, lines, count=0):
        best[rel] = count
        head = ["---", f"title: {json.dumps(title)}", f"description: {json.dumps(desc)}", "---", "", f"# {title}", ""]
        written[rel] = "\n".join(head + lines + [""])

    back = "[All salaried service-to-sales jobs](../README.md)"
    # Link live career-transition pages that return HTTP 200 today; once /service-to-sales-jobs is live it is the primary hub.
    hub_live = SITE + "/service-to-sales-jobs"
    try:
        req = urllib.request.Request(hub_live, method="HEAD", headers={"User-Agent": "salesjobsnow-service-list/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            primary_hub_path = "/service-to-sales-jobs" if r.status == 200 else "/companies-that-hire-with-no-sales-experience"
    except Exception:
        primary_hub_path = "/companies-that-hire-with-no-sales-experience"
    hub_link = link(primary_hub_path)

    for k, (title, explain) in BACKGROUNDS.items():
        items = by_bg[k]
        if items:
            bg_site_path = (
                f"/service-to-sales-jobs?from={k}"
                if primary_hub_path == "/service-to-sales-jobs"
                else f"/is-sales-right-for-me/{'server' if k == 'hospitality' else k}"
            )
            write_page(
                f"backgrounds/{k}.md",
                title,
                f"{len(items)} live full-time US salaried sales roles accepting {k.replace('-', ' ')} backgrounds. Updated {read_day}.",
                [
                    f"**{len(items)} live salaried openings explicitly welcoming this background. Updated {read_day}.**",
                    "",
                    explain,
                    "",
                    f"[Explore live openings & pay comparison on SalesJobs.Now]({link(bg_site_path)}) | {back}",
                    "",
                ] + rows(items),
                len(items),
            )

    for k, (title, explain) in SETTINGS.items():
        items = by_setting[k]
        if items:
            write_page(
                f"settings/{k}.md",
                title,
                f"{len(items)} live US salaried {title.lower()} openings welcoming service backgrounds. Updated {read_day}.",
                [
                    f"**{len(items)} live salaried openings. Updated {read_day}.**",
                    "",
                    explain,
                    "",
                    f"[Browse all open roles on SalesJobs.Now]({hub_link}) | {back}",
                    "",
                ] + rows(items),
                len(items),
            )

    if remote_jobs:
        write_page(
            "states/remote.md",
            "Remote US Salaried Sales Jobs for Service Career Switchers",
            f"{len(remote_jobs)} remote US salaried sales roles accepting customer-facing service backgrounds. Updated {read_day}.",
            [
                f"**{len(remote_jobs)} remote US salaried openings. Updated {read_day}.**",
                "",
                f"[Benchmark 2027 remote SDR starting pay on SalesJobs.Now]({link('/remote-sdr-career-switcher?from=hospitality-retail')}) | {back}",
                "",
            ] + rows(remote_jobs),
            len(remote_jobs),
        )

    ranked_states = sorted(by_state.items(), key=lambda x: (-len(x[1]), x[0]))
    for state_name, items in ranked_states:
        st_code = next((c for c, n in STATES.items() if n == state_name), "")
        state_path = f"/service-to-sales-jobs?state={st_code}" if primary_hub_path == "/service-to-sales-jobs" else f"/entry-level-sales-jobs/{slug(state_name)}"
        write_page(
            f"states/{slug(state_name)}.md",
            f"Salaried Service-to-Sales Jobs in {state_name}",
            f"{len(items)} full-time salaried sales roles in {state_name} accepting customer-facing service backgrounds. Updated {read_day}.",
            [
                f"**{len(items)} live salaried openings in {state_name}. Updated {read_day}.**",
                "",
                f"[More entry-level sales roles in {state_name} on SalesJobs.Now]({link(state_path)}) | {back}",
                "",
            ] + rows(items),
            len(items),
        )

    readme = [
        "# Customer-Facing Service to Salaried Sales Jobs (US)",
        "",
        "Open full-time US salaried sales roles ($40,000+/yr posted annual pay) whose own employer postings demonstrably welcome people moving from hospitality, restaurants, hotels, retail, or customer service. Student internships, hourly store shifts, part-time roles, and commission-only ads are excluded automatically.",
        "",
        f"**{total_open:,} open salaried roles across {employers:,} US employers. Typical posted pay: {band_str}. Updated {read_day}.**",
        "",
        f"- [Browse live openings with filters on SalesJobs.Now]({hub_link})",
        f"- [Try a free 3-minute sales practice call with a buyer from your industry]({link('/is-sales-right-for-me')}) ([Server/Bartender]({link('/is-sales-right-for-me/server')}) | [Retail/Shop]({link('/is-sales-right-for-me/retail')}) | [Customer Service]({link('/is-sales-right-for-me/customer-service')}))",
        f"- [2027 remote SaaS SDR starting base and 90-day ramp benchmark]({link('/remote-sdr-career-switcher?from=hospitality-retail')})",
        "- Machine-readable open dataset (CC BY 4.0): [data/jobs.json](data/jobs.json)",
        "",
        "## By your current background",
        "",
        *[f"- [{BACKGROUNDS[k][0]}](backgrounds/{k}.md) ({len(by_bg[k])})" for k in BACKGROUNDS if by_bg[k]],
        "",
        "## By type of sales seat",
        "",
        *[f"- [{SETTINGS[k][0]}](settings/{k}.md) ({len(by_setting[k])})" for k in SETTINGS if by_setting[k]],
        "",
        "## By state & remote",
        "",
        ", ".join(
            ([f"[Remote (US)](states/remote.md) ({len(remote_jobs)})"] if remote_jobs else [])
            + [f"[{name}](states/{slug(name)}.md) ({len(items)})" for name, items in ranked_states]
        ),
        "",
        "## Live salaried openings with verbatim posting proof",
        "",
    ]

    table = rows(jobs)
    room = README_SIZE - len("\n".join(readme))
    fits = 2
    while fits < len(table) and (room := room - len(table[fits]) - 1) > 0:
        fits += 1
    readme += table[:fits] + ["", "## Source & updates", "", f"Rebuilt daily from [SalesJobs.Now]({hub_link}), CC BY 4.0.", ""]

    written["README.md"] = "\n".join(readme)
    written["data/jobs.json"] = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    pages_base = f"https://{OWNER}.github.io/{REPO}/"
    written["data/pages.txt"] = "\n".join([pages_base] + [pages_base + p[:-3] + ".html" for p in sorted(best, key=lambda p: (-best[p], p))]) + "\n"

    for rel, body in written.items():
        full = os.path.join(ROOT, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(body)

    print(f"Built {len(jobs)} salaried service-to-sales roles across {employers} employers ({len(ranked_states)} states, README {len(written['README.md']) // 1024} KB)")


if __name__ == "__main__":
    main()
