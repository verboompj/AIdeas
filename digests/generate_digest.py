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
INDEX = DIGESTS / "README.md"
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


def markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]<>#!|])", r"\\\1", re.sub(r"\s+", " ", value).strip())


def markdown_link(label: str, url: str) -> str:
    title = markdown_text(label)
    if not url:
        return title
    destination = url.replace(" ", "%20").replace("<", "%3C").replace(">", "%3E")
    return f"[{title}](<{destination}>)"


def render_markdown(entries_by_bucket: Dict[str, List[Dict[str, str]]], failures: List[str], now_utc: dt.datetime) -> str:
    date_label = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d")
    run_label = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def item_block(entry: Dict[str, str]) -> str:
        pub = entry["pub_date"]
        pub_label = pub.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if pub else "Unknown time"
        title = markdown_link(entry["title"], entry["link"] or "")
        summary = markdown_text(make_summary(entry["title"], entry["summary"], entry["source"]))
        tag = markdown_text(tag_for(entry["title"], entry["summary"]))
        source = markdown_text(entry["source"].replace("_", " ").title())
        return f"### {title}\n\n{pub_label} · {source}\n\n{summary}\n\n**{tag}**"

    buckets = [
        ("azure", "Azure", "No updates matched the last 26 hours from the available feeds."),
        ("github", "GitHub", "No GitHub changelog items matched the last 26 hours."),
        ("copilot", "Copilot", "No Copilot-related items matched the last 26 hours."),
    ]
    counts = " · ".join(f"{label}: {len(entries_by_bucket.get(key, []))} items" for key, label, _ in buckets)
    parts = [
        f"# Morning AI / Cloud digest — {date_label}",
        f"**Generated:** {run_label}\n\nA concise 26-hour view of Azure, GitHub, and Copilot updates.",
        counts,
    ]
    for key, label, empty in buckets:
        entries = entries_by_bucket.get(key, [])
        parts.append(f"## {label} ({len(entries)} recent items)")
        parts.extend(item_block(entry) for entry in entries)
        if not entries:
            parts.append(empty)

    parts.append("## Sources\n\n" + "\n".join(f"- {markdown_link(url, url)}" for url in URLS.values()))
    if failures:
        parts.append("## Feed failures\n\n" + "\n".join(f"- {markdown_text(failure)}" for failure in failures))
    parts.append("Generated by Morning AI/Cloud digest workflow · [All digests](README.md)")
    return "\n\n".join(parts) + "\n"


def render_index(files: List[Path]) -> str:
    issues = sorted(
        (path for path in files if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", path.name)),
        key=lambda path: path.name,
        reverse=True,
    )
    items = "\n".join(f"- [{path.stem}]({path.name})" for path in issues)
    return (
        "# Morning AI / Cloud digests\n\n"
        "Daily summaries of Azure, GitHub, and Copilot news. Newest first.\n\n"
        f"{items}\n\nGenerated by Morning AI/Cloud digest workflow\n"
    )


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

    DIGESTS.mkdir(parents=True, exist_ok=True)
    digest_name = now_utc.astimezone(dt.timezone.utc).strftime("%Y-%m-%d") + ".md"
    digest_path = DIGESTS / digest_name
    digest_path.write_text(render_markdown({"azure": azure, "github": github, "copilot": copilot}, failures, now_utc), encoding="utf-8")
    INDEX.write_text(render_index(list(DIGESTS.glob("*.md"))), encoding="utf-8")


if __name__ == "__main__":
    main()
