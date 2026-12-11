"""Перевірка детектора мови.

    uv run python scripts/eval_lang.py                    # метрики на tests/lang/dataset.yaml
    uv run python scripts/eval_lang.py --no-scorer        # лише правила, без lingua
    uv run python scripts/eval_lang.py --csv tests/lang/review.csv     # CSV для перевірки міток
    uv run python scripts/eval_lang.py --private result.json           # прогнати експорт чату (JSON)
    uv run python scripts/eval_lang.py --private ~/Downloads/ChatExport_X/   # або тека з messages*.html

--private приймає експорт історії з Telegram Desktop — JSON (result.json) або HTML (тека з
messages.html, messages2.html, ...) — і показує, на які повідомлення бот відреагував би.
Переслані повідомлення пропускаються. Результат пишеться в tests/lang/private/ (не комітиться).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from petlyuryk.lang import Detector, DetectorConfig, Lexicon, default_scorer  # noqa: E402
from petlyuryk.lang.evaluation import evaluate, export_review_csv, load_dataset  # noqa: E402
from petlyuryk.lang.lexicon import ExceptionsFile  # noqa: E402


class _TelegramHtml(HTMLParser):
    """Тексти повідомлень з HTML-експорту Telegram Desktop (``<div class="text">``, крім пересланих)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: list[str] = []
        self._divs: list[set[str]] = []
        self._capture_depth: int | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br" and self._capture_depth is not None:
            self._buffer.append("\n")
        if tag != "div":
            return
        classes = set((dict(attrs).get("class") or "").split())
        self._divs.append(classes)
        forwarded = any("forwarded" in c for c in self._divs[:-1])
        if self._capture_depth is None and "text" in classes and not forwarded:
            self._capture_depth = len(self._divs)
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        if tag != "div" or not self._divs:
            return
        if self._capture_depth == len(self._divs):
            text = re.sub(r"[ \t]+", " ", "".join(self._buffer)).strip()
            if text:
                self.texts.append(text)
            self._capture_depth = None
        self._divs.pop()

    def handle_data(self, data: str) -> None:
        if self._capture_depth is not None:
            self._buffer.append(data)


def _html_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]

    def order(p: Path) -> int:
        digits = p.stem.removeprefix("messages")
        return int(digits) if digits.isdigit() else 1

    return sorted(path.glob("messages*.html"), key=order)


def _telegram_texts(path: Path) -> list[str]:
    if path.is_dir() or path.suffix.lower() in {".html", ".htm"}:
        from_html: list[str] = []
        for file in _html_files(path):
            parser = _TelegramHtml()
            parser.feed(file.read_text(encoding="utf-8"))
            from_html += parser.texts
        if not from_html:
            raise SystemExit(f"У {path} не знайдено повідомлень (очікувались messages*.html або result.json)")
        return from_html
    data = json.loads(path.read_text(encoding="utf-8"))
    texts: list[str] = []
    for msg in data.get("messages", []):
        raw = msg.get("text", "")
        if isinstance(raw, list):
            raw = "".join(part if isinstance(part, str) else part.get("text", "") for part in raw)
        if raw and msg.get("type") == "message" and not msg.get("forwarded_from"):
            texts.append(raw)
    return texts


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dataset", type=Path, default=ROOT / "tests/lang/dataset.yaml")
    parser.add_argument("--no-scorer", action="store_true", help="не використовувати lingua")
    parser.add_argument("--csv", type=Path, help="записати CSV для перевірки міток")
    parser.add_argument("--private", type=Path, help="експорт чату Telegram Desktop (result.json)")
    parser.add_argument(
        "--exceptions",
        type=Path,
        default=ROOT / "config/exceptions.txt",
        help="файл виключень (за замовчуванням config/exceptions.txt, як у бота)",
    )
    parser.add_argument(
        "--allow-scorer-only",
        action="store_true",
        help="рахувати RU і без явно російських слів (як PETLYURYK_RU_REQUIRE_MARKER=false)",
    )
    args = parser.parse_args()

    scorer = None if args.no_scorer else default_scorer()
    # За замовчуванням — як у бота (Settings.ru_require_marker = True).
    lexicon = Lexicon.default().with_exceptions(ExceptionsFile(args.exceptions).words)
    detector = Detector(
        lexicon=lexicon, scorer=scorer, config=DetectorConfig(require_ru_marker=not args.allow_scorer_only)
    )
    print(f"Оцінювач: {'lingua' if scorer else 'немає (лише правила)'}\n")

    if args.private:
        texts = _telegram_texts(args.private)
        flagged = [(t, detector.detect(t)) for t in texts]
        flagged = [(t, d) for t, d in flagged if d.is_russian]
        out_dir = ROOT / "tests/lang/private"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / "flagged.txt"
        with out.open("w", encoding="utf-8") as fh:
            for text, det in flagged:
                fh.write(f"{text}\n    → {det.reason}\n")
        langs = Counter(detector.detect(t).lang for t in texts)
        print(f"Повідомлень: {len(texts)}; RU: {langs['RU']}, UK: {langs['UK']}, UNKNOWN: {langs['UNKNOWN']}")
        print(f"Список повідомлень, на які бот відреагував би: {out}")
        words = Counter(tok.text for _, det in flagged for tok in det.tokens if tok.label == "ru")
        # «Вирішальне» слово: єдине російське слово в повідомленні — якщо внести його в exceptions.txt,
        # бот на це повідомлення вже не відреагує.
        sole = Counter(
            ru[0]
            for ru in ([tok.text for tok in det.tokens if tok.label == "ru"] for _, det in flagged)
            if len(set(ru)) == 1
        )
        scorer_only = [(t, d) for t, d in flagged if not any(tok.label == "ru" for tok in d.tokens)]
        if words:
            print("\nНайчастіші слова, які детектор вважає російськими (кандидати в exceptions.txt,")
            print("якщо це насправді українські слова, імена чи мемні вирази вашої групи).")
            print("«лише воно» — скільки повідомлень бот пропустив би, якщо внести слово у виключення:")
            print("  усього  лише воно  слово")
            for word, count in words.most_common(40):
                print(f"  {count:6}  {sole[word]:9}  {word}")
        if scorer_only:
            print(
                f"\nБез жодного явно російського слова (рішення лише за lingua): {len(scorer_only)} "
                f"— у {out.name} вони позначені «лише нейтральні слова»; серед них шукайте хибні спрацювання."
            )
        return 0

    items = load_dataset(args.dataset)
    if args.csv:
        export_review_csv(detector, items, args.csv)
        print(f"CSV записано: {args.csv}")
    print(evaluate(detector, items).format())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
