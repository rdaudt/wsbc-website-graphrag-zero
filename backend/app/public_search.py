"""Capture one WorkSafeBC public search answer in a local browser."""

import argparse
from datetime import datetime, timezone
import json
import sys
from urllib.parse import urlsplit


CHAT_URL = "https://aiwebsitesearch.online.worksafebc.com/Chat"


class CaptureError(Exception):
    """The public search did not return a capturable answer."""


def capture(page, question, timeout_ms, *, manual_submit=False):
    page.goto(CHAT_URL, wait_until="domcontentloaded", timeout=timeout_ms)
    question_box = page.get_by_role("textbox", name="Type your question here")
    question_box.fill(question, timeout=timeout_ms)
    messages = page.locator("#messagesContainer")
    if manual_submit:
        print("Click Send in the browser to submit the prefilled question.", file=sys.stderr)
        submitted = messages.locator(".user-message .message-content")
        submitted.and_(page.get_by_text(question, exact=True)).wait_for(timeout=timeout_ms)
    else:
        page.locator("#chatForm button[type=submit]").click(timeout=timeout_ms)

    reply = messages.locator(".assistant-message:not(.typing-message):visible")
    error = messages.locator(".error-message:visible")
    outcome = reply.or_(error).first
    outcome.wait_for(timeout=timeout_ms)
    if error.count():
        raise CaptureError(error.first.inner_text().strip())

    body = reply.first.locator(".message-content")
    answer_text = body.inner_text().strip()
    if not answer_text:
        raise CaptureError("The public search displayed an empty answer.")

    if not reply.first.locator(".message-feedback[data-message-id]").count():
        # The chat renders service errors as assistant messages without a response ID.
        raise CaptureError(answer_text)

    links = body.locator(".answer-sources-list a[href]")
    if not links.count():
        links = body.locator("a[href]")
    sources = {}
    for link in links.evaluate_all(
        "(links) => links.map(link => ({ title: link.innerText.trim(), url: link.href }))"
    ):
        url = link["url"]
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.netloc:
            sources.setdefault(url, {"title": link["title"] or url, "url": url})

    return {
        "status": "ok",
        "question": question,
        "answer": answer_text,
        "sources": list(sources.values()),
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="A public-information question without personal details")
    parser.add_argument("--timeout", type=int, default=120, help="Wait per browser step in seconds")
    parser.add_argument("--manual-submit", action="store_true", help="Click Send yourself in the browser")
    args = parser.parse_args()
    question = args.question.strip()
    if not question or args.timeout <= 0:
        parser.error("Supply a nonempty question and a positive timeout.")

    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError:
        print("Install Playwright with python -m pip install playwright.", file=sys.stderr)
        return 1

    print("Review the terms and complete any challenge in the browser window.", file=sys.stderr)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            try:
                result = capture(
                    browser.new_page(), question, args.timeout * 1000, manual_submit=args.manual_submit
                )
            finally:
                browser.close()
    except TimeoutError:
        print("Timed out waiting for the public chat or its completed answer.", file=sys.stderr)
        return 1
    except (CaptureError, Error) as exc:
        print(f"Public search capture failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
