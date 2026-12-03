"""Drive the real page in headless Chrome against the mock (MOCKED: no OpenAI call is made).

Not part of pytest: it needs Playwright and an installed Google Chrome.

    pip install playwright
    python -m tests.browser_check [screenshot_dir]
"""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
MOCK_PORT, APP_PORT = 8799, 8011
URL = f"http://127.0.0.1:{APP_PORT}/"
KEY, BAD_KEY = "sk-test-valid-key-0000", "sk-not-a-real-key-9999"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def wait_for(url: str) -> None:
    for _ in range(100):
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"{url} did not start")


def shot(page, name: str) -> None:
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)


def passed(label: str) -> None:
    print(f"  ok  {label}")


def main() -> None:
    env = {**os.environ, "FAKE_OPENAI_DELAY": "0.7", "AURA_OPENAI_BASE_URL": f"http://127.0.0.1:{MOCK_PORT}/v1",
           "AURA_REFERENCE_DATE": "2026-03-12"}
    servers = [
        subprocess.Popen([sys.executable, "-m", "tests.fake_openai", "--port", str(MOCK_PORT)], cwd=ROOT, env=env),
        subprocess.Popen([sys.executable, "-m", "aura", "--port", str(APP_PORT), "--no-browser"], cwd=ROOT, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
    ]
    try:
        wait_for(URL)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1100, "height": 900},
                                    permissions=["clipboard-read", "clipboard-write"])
            asks = []
            page.on("request", lambda r: asks.append(r) if r.url.endswith("/api/ask") else None)
            page.goto(URL)
            result, question, key = page.locator("#result"), page.locator("#question"), page.locator("#api-key")

            # 1. Initial layout
            expect(page.get_by_label("OpenAI API key")).to_have_attribute("type", "password")
            expect(page.locator("h1.wordmark")).to_have_text("Aura")
            expect(result).to_be_hidden()
            assert key.bounding_box()["y"] < page.locator("h1.wordmark").bounding_box()["y"] < question.bounding_box()["y"]
            shot(page, "1-initial")
            assert page.evaluate("getComputedStyle(document.querySelector('h1.wordmark')).color") == "rgb(40, 96, 79)"
            passed("key field (masked, labelled) above the wordmark, search box, result hidden")

            # 1b. Pasting into the key field: keyboard paste, the Paste button, and Show/Hide
            copied = f"- [ ] {KEY}\n"                               # a key copied with a list marker and a line break
            page.evaluate("text => navigator.clipboard.writeText(text)", copied)
            key.click()
            page.keyboard.press("ControlOrMeta+V")
            expect(key).to_have_value(KEY)
            key.fill("")
            page.get_by_role("button", name="Paste").click()
            expect(key).to_have_value(KEY)
            expect(page.locator("#key-help")).to_contain_text(f"Key entered ({len(KEY)} characters)")
            page.get_by_role("button", name="Show").click()
            expect(key).to_have_attribute("type", "text")
            page.get_by_role("button", name="Hide").click()
            expect(key).to_have_attribute("type", "password")
            key.fill("")
            passed("key field accepts Cmd/Ctrl+V and the Paste button, keeps only the key, and can be shown or hidden")

            # 2. Sample questions: keyboard-accessible list, seed order, click fills and submits
            key.fill(KEY)
            toggle = page.get_by_role("button", name="Sample Questions")
            toggle.focus()
            page.keyboard.press("Enter")
            expect(toggle).to_have_attribute("aria-expanded", "true")
            items = page.locator("#samples button")
            expect(items).to_have_count(20)
            seed = [line.split(",", 2)[2] for line in (ROOT / "input" / "questions_seed.csv").read_text().splitlines()[1:]]
            assert items.all_text_contents()[:10] == seed
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement.textContent") == seed[0]
            page.keyboard.press("Escape")
            expect(toggle).to_have_attribute("aria-expanded", "false")
            expect(toggle).to_be_focused()
            shot_before = question.bounding_box()["y"]
            toggle.click()
            shot(page, "2-samples-open")
            items.nth(3).click()                                   # Q4
            passed("Sample Questions: Enter opens, Tab reaches items, Escape closes, 20 items, seed order and wording")

            # 3. Loading state appears at once, in the result block, with the animated border
            expect(result).to_be_visible()
            expect(result.locator(".thinking")).to_have_text("Thinking...")
            expect(question).to_have_value(seed[3])
            assert "loading" in result.get_attribute("class")
            assert page.evaluate("getComputedStyle(document.getElementById('result')).animationName") == "sweep"
            assert "conic-gradient" in page.evaluate("getComputedStyle(document.getElementById('result')).backgroundImage")
            expect(question).to_be_disabled()
            expect(page.locator("#go")).to_be_disabled()
            page.evaluate("document.getElementById('search').requestSubmit()")   # a second submit while busy
            shot(page, "3-thinking")
            expect(result).not_to_have_class("loading", timeout=15000)
            assert len(asks) == 1, f"duplicate submission: {len(asks)} requests"
            assert question.bounding_box()["y"] < shot_before - 40          # controls moved up
            assert page.evaluate("getComputedStyle(document.getElementById('result')).animationName") == "none"
            expect(result).to_contain_text("Question" + seed[3])
            expect(result).to_contain_text("1. A110 (Truck-52, North): 268 idle minutes".replace("1. ", ""))
            expect(result).to_contain_text("daily_asset_metrics.csv")
            expect(result).to_contain_text("API calls: 1 Decisions + 1 Responses")
            shot(page, "4-ranking-answer")
            passed("sample click fills the box and submits; 'Thinking...' with moving multicolour border; one request; answer and evidence replace it")

            # 4. Typed question
            question.fill("What does error code E104 mean?")
            page.keyboard.press("Enter")
            expect(result.locator(".thinking")).to_have_text("Thinking...")
            expect(result).not_to_have_class("loading", timeout=15000)
            expect(result).to_contain_text("QuestionWhat does error code E104 mean?")
            expect(result).to_contain_text("Sources")
            passed("typed question follows the same path")

            # 5. Clarification, then a reply as a new turn
            question.fill("Show me the problem assets.")
            page.keyboard.press("Enter")
            expect(result.locator(".badge")).to_have_text("Clarification needed", timeout=15000)
            reply = page.get_by_label("Your reply to Aura's question")
            expect(reply).to_be_focused()
            shot(page, "5-clarification")
            reply.fill("North region assets with zero trips on 2026-03-11")
            page.keyboard.press("Enter")
            expect(result.locator(".thinking")).to_have_text("Thinking...")
            expect(result.locator(".badge")).to_have_text("Answer", timeout=15000)
            expect(result).to_contain_text("QuestionShow me the problem assets.")
            expect(result).to_contain_text("You replied: North region assets with zero trips on 2026-03-11")
            expect(result).to_contain_text("A101")
            shot(page, "6-after-reply")
            passed("clarification shows a reply field; the reply keeps the original question and returns an answer")

            # 6. Invalid credentials, corrected, retried without retyping
            key.fill(BAD_KEY)
            question.fill("Which assets in the North region had zero trips on 2026-03-11?")
            page.keyboard.press("Enter")
            expect(result.locator(".badge")).to_have_text("Could not answer", timeout=15000)
            expect(result).to_contain_text("OpenAI rejected the API key")
            expect(result).not_to_have_class("loading")
            assert BAD_KEY not in result.inner_text()
            expect(question).to_have_value("Which assets in the North region had zero trips on 2026-03-11?")
            shot(page, "7-invalid-key")
            key.fill(KEY)
            page.get_by_role("button", name="Retry").click()
            expect(result.locator(".badge")).to_have_text("Answer", timeout=15000)
            expect(result).to_contain_text("A110")
            passed("invalid key gives an actionable error, animation stops, Retry reuses the question with the corrected key")

            # 7. Missing-data case
            question.fill("Which 5 assets had the highest idle time on 2026-03-12?")
            page.keyboard.press("Enter")
            expect(result.locator(".badge")).to_have_text("Evidence limitation", timeout=15000)
            expect(result).to_contain_text("outside daily_asset_metrics coverage (2026-03-10 to 2026-03-11)")
            shot(page, "8-missing-data")
            passed("date outside coverage is reported as an evidence limitation, not as a ranking")

            # 8. The key stays in page memory only
            stored = page.evaluate("[localStorage.length, sessionStorage.length, document.cookie]")
            assert stored == [0, 0, ""], stored
            assert all(KEY not in r.url and BAD_KEY not in r.url and KEY not in (r.post_data or "") for r in asks)
            assert all(r.headers.get("x-openai-api-key") for r in asks)
            page.reload()
            expect(key).to_have_value("")
            passed("no key in localStorage, sessionStorage, cookies, URLs or request bodies; gone after reload")

            # 9. Reduced motion: static coloured border
            calm = browser.new_context(reduced_motion="reduce").new_page()
            calm.goto(URL)
            calm.locator("#api-key").fill(KEY)
            calm.locator("#question").fill(seed[1])
            calm.keyboard.press("Enter")
            expect(calm.locator("#result .thinking")).to_have_text("Thinking...")
            style = calm.evaluate("(() => { const s = getComputedStyle(document.getElementById('result')); return [s.animationName, s.backgroundImage]; })()")
            assert style[0] == "none" and "conic-gradient" in style[1], style
            shot(calm, "9-reduced-motion")
            expect(calm.locator("#result .badge")).to_have_text("Answer", timeout=15000)
            passed("prefers-reduced-motion: static coloured border, same 'Thinking...' text")
            browser.close()

        servers[1].terminate()
        log = servers[1].communicate(timeout=5)[0]
        assert KEY not in log and BAD_KEY not in log, "API key found in the server log"
        passed("server log contains no key")
        print("Browser check passed (mocked OpenAI).")
    finally:
        for server in servers:
            if server.poll() is None:
                server.terminate()


if __name__ == "__main__":
    main()
