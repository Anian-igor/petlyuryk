"""Перевірка детектора мови.

    uv run python scripts/eval_lang.py                    # метрики на tests/lang/dataset.yaml
    uv run python scripts/eval_lang.py --no-scorer        # лише правила, без lingua
    uv run python scripts/eval_lang.py --csv tests/lang/review.csv     # CSV для перевірки міток
    uv run python scripts/eval_lang.py --private result.json           # прогнати експорт чату

--private приймає експорт історії з Telegram Desktop (JSON) і показує, на які повідомлення
бот відреагував би. Результат пишеться в tests/lang/private/ (не комітиться).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from petlyuryk.lang import Detector, default_scorer  # noqa: E402
from petlyuryk.lang.evaluation import evaluate, export_review_csv, load_dataset  # noqa: E402


def _telegram_texts(path: Path) -> list[str]:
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
    args = parser.parse_args()

    scorer = None if args.no_scorer else default_scorer()
    detector = Detector(scorer=scorer)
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
        return 0

    items = load_dataset(args.dataset)
    if args.csv:
        export_review_csv(detector, items, args.csv)
        print(f"CSV записано: {args.csv}")
    print(evaluate(detector, items).format())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
