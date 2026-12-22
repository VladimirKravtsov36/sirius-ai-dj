"""Opt-in browser acceptance. Each case requests one real GPU generation."""
import argparse
import getpass
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from agent.acestep import validate_cover_audio

CASES = {
    "jazz": "Сделай Slipknot — Psychosocial в стиле джаз",
    "reference": "Сделай МакSим — Знаешь ли ты в стиле Rammstein — Du Hast",
}


def run_case(page, case, target):
    field = page.locator("#prompt")
    field.fill(CASES[case])
    field.press("Enter")
    expect(page.locator("#messages .bot").last).to_be_visible(timeout=180000)
    if field.is_enabled() and not page.locator("#downloadBtn").is_visible():
        raise RuntimeError(page.locator("#messages .bot").last.inner_text()[:250])
    expect(field).to_be_enabled(timeout=1800000)
    expect(page.locator("#downloadBtn")).to_be_visible()
    page.reload(wait_until="domcontentloaded")
    page.locator("#playBtn").click()
    audio = page.locator("audio")
    page.wait_for_function("document.querySelector('audio').currentTime > 0", timeout=90000)
    page.locator("#playBtn").click()
    page.locator("#seekBar").press("Home")
    page.wait_for_function("document.querySelector('audio').currentTime < 0.1")
    with page.expect_download(timeout=90000) as downloaded:
        page.locator("#downloadBtn").click()
    if downloaded.value.url != audio.evaluate("a => a.src"):
        raise RuntimeError("В плеере и загрузке разные записи")
    downloaded.value.save_as(target)
    result = validate_cover_audio(target.read_bytes(), expected_sample_rate=48000,
                                  expected_duration_s=audio.evaluate("a => a.duration"))
    print(f"{case}: {result.duration_ms / 1000:.1f} с, {result.sample_rate} Гц, {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if not url.hostname or (url.scheme != "https" and not (
            url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
        parser.error("Нужен HTTPS или локальный туннель")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    password = os.environ.get("RAVIX_PASSWORD") or getpass.getpass("Пароль RAVIX: ")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed)
        for case in ([args.case] if args.case else CASES):
            page = browser.new_page()
            page.goto(args.url, wait_until="domcontentloaded")
            if urlsplit(page.url).netloc != url.netloc or urlsplit(page.url).scheme != url.scheme:
                raise RuntimeError("При открытии изменился адрес сервера")
            page.get_by_label("Пароль").fill(password)
            page.get_by_text("Войти", exact=True).click()
            expect(page.locator("#prompt")).to_be_enabled(timeout=30000)
            run_case(page, case, args.out / (case + ".wav"))
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
