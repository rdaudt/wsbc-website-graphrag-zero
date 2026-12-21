import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from lxml import html


HOST = "www.worksafebc.com"
BLOCKS = "p li dt dd tr blockquote pre".split()
HEADINGS = {f"h{level}" for level in range(1, 7)}
PDF = re.compile(r"\.pdf(?:$|[?#&\s])", re.I)
IDENTIFIER = re.compile(r"^(?:section\s+)?(g?\d+\.\d+(?:\([a-z0-9]+\))*)(?![\w.(])", re.I)


def normalize(text):
    return " ".join(text.split())


def digest(value):
    return hashlib.sha256(value).hexdigest()


def identifier(text):
    match = IDENTIFIER.match(text)
    return match[1].casefold() if match else None


def classify(tree, main, url, words):
    if urlsplit(url).path.rstrip("/").endswith("/share-a-link"):
        return "utility"
    for node in tree.xpath("//iframe|//embed|//object|//meta"):
        if node.tag == "meta" and node.get("http-equiv", "").lower() != "refresh":
            continue
        target = " ".join(node.get(key, "") for key in ("src", "data", "content"))
        if PDF.search(target) or node.get("type", "").lower() == "application/pdf":
            return "pdf_wrapper" if words < 200 or node.tag == "meta" else "review_pdf_embed"
    for form in main.xpath(".//form"):
        if re.search(r"\bdownload\s+pdf\b", normalize(form.text_content()), re.I):
            return "pdf_wrapper" if words < 200 else "review_pdf_form"
    return "included" if words else "no_main_text"


def extract(path, url, raw=None):
    if raw is None:
        raw = path.read_bytes()
    if raw.lstrip().startswith(b"%PDF-"):
        return "pdf", None
    try:
        tree = html.document_fromstring(raw, parser=html.HTMLParser(no_network=True))
    except (ValueError, html.etree.ParserError):
        return "invalid_html", None
    mains = tree.xpath("//main|//article")
    if not mains:
        return "no_main_text", None
    main = mains[0]
    title = normalize(tree.xpath("string(//title)"))
    title = re.sub(r"\s+-\s+WorkSafeBC$", "", title)
    if not title:
        title = normalize(main.xpath("string(.//h1)"))
    breadcrumbs = [normalize(n.text_content()) for n in main.xpath(
        ".//*[contains(concat(' ', normalize-space(@class), ' '), ' breadcrumb-item ')]"
    )]
    for node in main.xpath(
        ".//script|.//style|.//noscript|.//nav|.//aside|.//footer|"
        ".//*[@aria-hidden='true' or contains(@class,'breadcrumb_content_wrapper') "
        "or contains(@class,'side_menu') or contains(@class,'side-menu') "
        "or contains(@class,'visually-hidden')]"
    ):
        node.drop_tree()
    legal = urlsplit(url).path
    kind = "unknown"
    for segment, label in (("/ohs-guidelines/", "guideline"), ("/ohs-regulation/", "regulation"),
                           ("/ohs-policies/", "policy")):
        if segment in legal:
            kind = label
            break
    counts = Counter(main.xpath(".//*[@id]/@id") + main.xpath(".//a[@name]/@name"))
    body = normalize(main.text_content())
    status = classify(tree, main, url, len(body.split()))
    if status != "included":
        return status, None
    for form in main.xpath(".//form"):
        form.drop_tree()
    entries = []
    headings = []
    active_anchor = None
    pending_anchor = None
    section_key = 0
    for node in main.iterdescendants():
        if not isinstance(node.tag, str):
            continue
        tag = node.tag
        if tag == "a" and node.get("name") and counts[node.get("name")] == 1:
            pending_anchor = node.get("name")
        if tag not in HEADINGS and tag not in BLOCKS:
            continue
        if any(parent.tag in BLOCKS for parent in node.iterancestors() if parent != main):
            continue
        if tag == "tr":
            value = " | ".join(normalize(cell.text_content()) for cell in node.xpath("./th|./td"))
        else:
            value = normalize(node.text_content())
        if not value:
            continue
        anchor = node.get("id") or next(iter(node.xpath("./a[@name]/@name")), None)
        anchor = anchor if counts[anchor] == 1 else pending_anchor
        if tag in HEADINGS:
            level = int(tag[1])
            headings = [(depth, text) for depth, text in headings if depth < level]
            headings.append((level, value))
        if tag in HEADINGS or anchor:
            section_key += 1
            active_anchor = anchor
        pending_anchor = None
        entries.append((section_key, [text for _, text in headings], active_anchor, value))
    if not entries:
        return "no_main_text", None
    return "included", {
        "title": title, "raw_hash": digest(raw), "type": kind,
        "language": tree.get("lang"), "breadcrumbs": list(dict.fromkeys(breadcrumbs)),
        "entries": entries,
        "links": main.xpath(".//a[@href]/@href"),
    }


def audit(manifest, root, html_root, capture_raw=None):
    root, html_root = root.resolve(), html_root.resolve()
    seen_urls, seen_paths = set(), set()
    with manifest.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            url = row.get("source_url") or row.get("url")
            local = row.get("local_path") or row.get("file")
            record = {"url": url, "file": local, "downloaded_at": row.get("downloaded_at", row.get("fetched_at"))}
            parsed = urlsplit(url or "")
            path = (root / local).resolve() if local else None
            mime = row.get("content_type", "").lower()
            raw = None
            if (capture_raw and path and not Path(local).is_absolute()
                    and path.is_relative_to(html_root) and path.is_file()):
                raw = path.read_bytes()
                record.update(capture_raw(path, raw))
                record.update(http_status=row.get("status"), content_type=row.get("content_type"))
            if parsed.scheme != "https" or parsed.netloc != HOST or parsed.fragment:
                reason = "invalid_url"
            elif not path or Path(local).is_absolute() or not path.is_relative_to(html_root):
                reason = "unsafe_path"
            elif url in seen_urls or path in seen_paths:
                reason = "conflicting_mapping"
            else:
                seen_urls.add(url)
                seen_paths.add(path)
                if not path.is_file():
                    reason = "missing"
                elif str(row.get("status", 200)) != "200":
                    reason = "http_status"
                elif "application/pdf" in mime or PDF.search(parsed.path):
                    reason = "pdf"
                elif mime and not mime.startswith("text/html"):
                    reason = "unsupported_mime"
                else:
                    reason, page = extract(path, url, raw)
                    if page is not None:
                        record["page"] = page
            record["reason"] = reason
            yield record
    for path in sorted(html_root.rglob("*.html")):
        if path.resolve() not in seen_paths and path.is_relative_to(root):
            record = {"url": None, "file": path.relative_to(root).as_posix(), "reason": "unlisted"}
            if capture_raw and path.resolve().is_relative_to(html_root):
                record.update(capture_raw(path, path.read_bytes()))
            yield record
