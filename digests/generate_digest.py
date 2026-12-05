#!/usr/bin/env python3
import datetime as dt
import html
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DIGESTS = ROOT / "digests"
INDEX = DIGESTS / "index.html"
URLS = {
    "azure_release": "https://www.microsoft.com/releasecommunications/api/v2/azure/rss",
    "azure_blog": "https://azure.microsoft.com/en-us/blog/feed/",
    "github": "https://github.blog/changelog/feed/",
    "m365": "https://www.microsoft.com/en-us/microsoft-365/blog/feed/",
}


def clean_text(value: str) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \n\t")


def first_text(node: ET.Element, tag: str) -> str:
    found = node.find(tag)
    if found is None:
        return ""
    return clean_text(found.text or "")


def item_date(item: ET.Element) -> Optional[dt.datetime]:
    candidates = [first_text(item, "pubDate"), first_text(item, "updated"), first_text(item, "published")]
    for s in candidates:
        if not s:
            continue
        parsed = parsedate_to_datetime(s)
        if parsed is not None:
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
    return None


def item_link(item: ET.Element) -> str:
    link = item.find("link")
    if link is not None and (link.text or "").strip():
        return (link.text or "").strip()
    return ""


def item_title(item: ET.Element) -> str:
    return clean_text(item.findtext("title") or "")


def item_summary(item: ET.Element) -> str:
    summary = clean_text(item.findtext("description") or "")
    if summary:
        summary = re.sub(r"\s+", " ", summary)
        if len(summary) > 220:
            summary = summary[:217].rstrip() + "…"
        return summary
    return clean_text(item.findtext("content:encoded") or "")


def fetch_feed(name: str, url: str) -> Tuple[List[Dict[str, str]], str]:
    cmd = ["curl", "-sSL", "--max-time", "30", url]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        text = result.stdout
        return parse_feed(name, text), ""
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip() or "curl failed"
        return [], f"{name}: {stderr}"


def parse_feed(name: str, raw: str) -> List[Dict[str, str]]:
    try:
        root = ET.fromstring(raw.encode("utf-8", errors="ignore"))
    except ET.ParseError:
        return []

    entries = []
    for item in root.findall(".//item"):
        title = item_title(item)
        desc = item_summary(item)
        link = item_link(item)
        pub = item_date(item)
        if not title:
            continue
        entries.append({
            "source": name,
            "title": title,
            "summary": desc,
            "link": link,
            "pub_date": pub,
            "raw_date": item_date(item),
        })
    return entries


def make_summary(title: str, summary: str, source: str) -> str:
    text = summary or title
    text = clean_text(text)
    lower = (title + " " + summary).lower()

    if "copilot" in lower:
        if "model" in lower or "deprecated" in lower:
            return "This update changes how Copilot models are surfaced and managed, which matters for teams standardizing on supported AI workflows."
        return "This update strengthens the Copilot experience in everyday developer and productivity workflows, with practical implications for adoption and governance."

    if "preview" in lower or "public preview" in lower:
        return "This preview expands Azure capabilities for builders and platform teams, giving early adopters a chance to evaluate the new path before broad rollout."
    if "generally available" in lower or "launched" in lower:
        return "This launch moves the capability into a production-ready path, which should reduce friction for teams planning real deployments."
    if "deprecated" in lower:
        return "This change affects upgrade planning and compatibility, so teams should review current workflows before relying on the older path."
    return "This update improves the platform or service area behind the announcement, making it easier to automate, govern, or ship work more confidently."


def tag_for(title: str, summary: str) -> str:
    text = (title + " " + summary).lower()
    if "preview" in text:
        return "Why it matters: Preview access"
    if "generally available" in text or "launched" in text:
        return "Why it matters: Production-ready"
    if "deprecated" in text:
        return "Why it matters: Migration note"
    if "copilot" in text:
        return "Why it matters: Copilot workflow"
    return "Why it matters: Platform update"


def render_html(entries_by_bucket: Dict[str, List[Dict[str, str]]], failures: List[str], now_utc: dt.datetime) -> str:
    date_label = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d")
    run_label = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def item_block(bucket: str, entry: Dict[str, str]) -> str:
        pub = entry["pub_date"]
        pub_label = pub.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if pub else "Unknown time"
        title = html.escape(entry["title"])
        link = html.escape(entry["link"] or "")
        summary = html.escape(make_summary(entry["title"], entry["summary"], entry["source"]))
        tag = html.escape(tag_for(entry["title"], entry["summary"]))
        source = html.escape(entry["source"].replace("_", " ").title())
        return f"""
      <article class=\"item\">
        <div class=\"meta\">{pub_label} · {source}</div>
        <h3><a href=\"{link}\" target=\"_blank\" rel=\"noopener\">{title}</a></h3>
        <p>{summary}</p>
        <p class=\"tag\">{tag}</p>
      </article>"""

    azure_items = entries_by_bucket.get("azure", [])
    github_items = entries_by_bucket.get("github", [])
    copilot_items = entries_by_bucket.get("copilot", [])

    azure_block = "\n".join(item_block("azure", item) for item in azure_items) if azure_items else '<p class="empty">No updates matched the last 26 hours from the available feeds.</p>'
    github_block = "\n".join(item_block("github", item) for item in github_items) if github_items else '<p class="empty">No GitHub changelog items matched the last 26 hours.</p>'
    copilot_block = "\n".join(item_block("copilot", item) for item in copilot_items) if copilot_items else '<p class="empty">No Copilot-related items matched the last 26 hours.</p>'

    source_lines = "\n".join(f'        <a class="source" href="{url}">{url}</a>' for url in URLS.values())
    fail_lines = "".join(f'        <li>{html.escape(f)}</li>' for f in failures)
    if fail_lines:
        fail_lines = '      <p class="warn">Feed failures: <ul>' + fail_lines + '</ul></p>'

    return f"""<!DOCTYPE html>
<html lang=\"en\">
<head>
  <meta charset=\"UTF-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />
  <title>Morning AI/Cloud Digest — {date_label}</title>
  <style>
    :root {{ color-scheme: light; --bg: #0b1020; --panel: #ffffff; --ink: #172033; --muted: #5c6b85; --line: #dfe4ee; --accent: #0078d4; --accent2: #6c63ff; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, \"Segoe UI\", Arial, sans-serif; background: linear-gradient(180deg, #f5f8ff 0%, #ffffff 45%); color: var(--ink); }}
    main {{ max-width: 980px; margin: 0 auto; padding: 18px 14px 36px; }}
    header {{ border: 1px solid var(--line); background: rgba(255,255,255,0.92); border-radius: 18px; padding: 16px; box-shadow: 0 10px 30px rgba(13, 27, 53, 0.08); }}
    h1 {{ font-size: clamp(1.5rem, 4vw, 2rem); margin: 0 0 6px; }}
    .sub {{ color: var(--muted); margin: 0 0 8px; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; color: var(--muted); font-size: 0.95rem; }}
    .chip {{ border: 1px solid var(--line); border-radius: 999px; padding: 6px 10px; background: #fff; }}
    section {{ margin-top: 16px; border: 1px solid var(--line); background: rgba(255,255,255,0.93); border-radius: 18px; padding: 14px; box-shadow: 0 8px 24px rgba(13, 27, 53, 0.07); }}
    h2 {{ font-size: 1.02rem; margin: 0 0 10px; }}
    .count {{ color: var(--muted); font-weight: 500; font-size: 0.95rem; }}
    .item {{ border-top: 1px solid var(--line); padding: 10px 0; }}
    .item:first-child {{ border-top: none; padding-top: 0; }}
    .meta {{ color: var(--muted); font-size: 0.88rem; text-transform: uppercase; letter-spacing: .08em; }}
    h3 {{ font-size: 1rem; margin: 4px 0 6px; line-height: 1.35; }}
    h3 a {{ color: var(--accent); text-decoration: none; }}
    h3 a:hover {{ text-decoration: underline; }}
    p {{ margin: 6px 0; color: #26324a; line-height: 1.45; }}
    .tag {{ color: var(--muted); font-size: 0.92rem; }}
    .empty {{ color: var(--muted); font-style: italic; }}
    .warn {{ color: #8a5a00; font-size: 0.92rem; }}
    footer {{ margin-top: 16px; color: var(--muted); font-size: 0.92rem; border-top: 1px solid var(--line); padding-top: 10px; }}
    .foot-list {{ line-height: 1.5; }}
    a.source {{ color: var(--accent); text-decoration: none; }}
    a.source:hover {{ text-decoration: underline; }}
    @media (max-width: 640px) {{ main {{ padding: 10px 10px 26px; }} header, section {{ border-radius: 14px; }} }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>Morning AI / Cloud digest</h1>
      <p class=\"sub\">A concise 26-hour view of Azure, GitHub, and Copilot updates.</p>
      <div class=\"chips\">
        <span class=\"chip\">Date: {date_label}</span>
        <span class=\"chip\">Run: {run_label}</span>
        <span class=\"chip\">Azure: {len(azure_items)} items</span>
        <span class=\"chip\">GitHub: {len(github_items)} items</span>
        <span class=\"chip\">Copilot: {len(copilot_items)} items</span>
      </div>
    </header>

    <section id=\"azure\">
      <h2>Azure <span class=\"count\">({len(azure_items)} recent items)</span></h2>
      {azure_block}
    </section>

    <section id=\"github\">
      <h2>GitHub <span class=\"count\">({len(github_items)} recent items)</span></h2>
      {github_block}
    </section>

    <section id=\"copilot\">
      <h2>Copilot <span class=\"count\">({len(copilot_items)} recent items)</span></h2>
      {copilot_block}
    </section>

    <footer>
      <p class=\"foot-list\"><strong>Sources:</strong>
{source_lines}
      </p>
      {fail_lines}
      <p>Generated by Morning AI/Cloud digest workflow</p>
    </footer>
  </main>
</body>
</html>
"""


def main() -> None:
    now_utc = dt.datetime.now(dt.timezone.utc)
    window_start = now_utc - dt.timedelta(hours=26)

    all_entries = []
    failures = []
    for name, url in URLS.items():
        entries, fail = fetch_feed(name, url)
        if fail:
            failures.append(fail)
        all_entries.extend(entries)

    azure = []
    github = []
    copilot = []

    for entry in all_entries:
        dt_value = entry.get("pub_date")
        if dt_value is None:
            continue
        if not (window_start <= dt_value <= now_utc):
            continue

        title = entry["title"]
        summary = entry["summary"]
        text = (title + " " + summary).lower()
        if entry["source"] in {"azure_release", "azure_blog"}:
            azure.append(entry)
            continue
        if entry["source"] == "github":
            if "copilot" in text:
                copilot.append(entry)
            else:
                github.append(entry)
            continue
        if entry["source"] == "m365" and "copilot" in text:
            copilot.append(entry)

    azure.sort(key=lambda x: x["pub_date"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    github.sort(key=lambda x: x["pub_date"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    copilot.sort(key=lambda x: x["pub_date"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)

    digest_name = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d") + ".html"
    digest_path = DIGESTS / digest_name
    digest_path.write_text(render_html({"azure": azure, "github": github, "copilot": copilot}, failures, now_utc), encoding="utf-8")

    # Update index.html from directory listing, newest first.
    files = sorted([p for p in DIGESTS.glob("*.html") if p.name != "index.html"], key=lambda p: p.name, reverse=True)
    items = "\n".join(f'    <li><a href="{p.name}">{dt.datetime.strptime(p.stem, "%Y-%m-%d").strftime("%B %d, %Y")}</a></li>' for p in files)
    INDEX.write_text("""<!DOCTYPE html>
<html lang=\"en\">
<head>
  <meta charset=\"UTF-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />
  <title>AI/Cloud Digest — All Issues</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, \"Segoe UI\", Helvetica, Arial, sans-serif; max-width: 680px; margin: 2rem auto; padding: 0 1rem; color: #172033; line-height: 1.6; }
    h1 { font-size: 1.5rem; margin-bottom: 0.2rem; }
    p.sub { color: #5c6b85; font-size: 0.95rem; margin-bottom: 1rem; }
    ul { list-style: none; padding: 0; margin: 0; }
    li { padding: 0.45rem 0; border-bottom: 1px solid #dfe4ee; }
    li:last-child { border-bottom: none; }
    a { color: #0078d4; text-decoration: none; font-weight: 500; }
    a:hover { text-decoration: underline; }
    footer { margin-top: 1.5rem; font-size: 0.88rem; color: #5c6b85; }
  </style>
</head>
<body>
  <h1>☀️ AI / Cloud Digest</h1>
  <p class=\"sub\">Daily summaries of Azure, GitHub, and Copilot news. Newest first.</p>
  <ul>
""" + items + "\n  </ul>\n  <footer>Generated by Morning AI/Cloud digest workflow</footer>\n</body>\n</html>\n", encoding="utf-8")


if __name__ == "__main__":
    main()
