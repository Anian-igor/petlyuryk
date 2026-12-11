"""Перевірити config/rules.yaml і config/exceptions.txt перед тим, як бот їх підхопить.

    python -m petlyuryk.check_config                          # PETLYURYK_RULES_PATH / ..._EXCEPTIONS_PATH
    python -m petlyuryk.check_config --rules my.yaml          # інший файл
    docker compose exec bot python -m petlyuryk.check_config  # у контейнері на сервері

Код виходу 0 — усе гаразд, 1 — є помилки (їх буде виведено).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from petlyuryk.lang.lexicon import parse_wordlist
from petlyuryk.resources import default_rules_path, load_resources, parse_rules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--rules", type=Path, default=default_rules_path())
    parser.add_argument(
        "--exceptions",
        type=Path,
        default=Path(os.environ.get("PETLYURYK_EXCEPTIONS_PATH") or "config/exceptions.txt"),
    )
    args = parser.parse_args(argv)
    ok = True

    try:
        rules = parse_rules(args.rules.read_text(encoding="utf-8"), load_resources().pools)
        print(f"✅ {args.rules}: правил — {len(rules)}")
    except OSError as exc:
        ok = False
        print(f"❌ {args.rules}: не вдалося прочитати ({exc.strerror})")
    except ValueError as exc:
        ok = False
        print(f"❌ {args.rules}:\n{exc}")

    try:
        words = parse_wordlist(args.exceptions.read_text(encoding="utf-8"))
        print(f"✅ {args.exceptions}: слів-виключень — {len(words)}")
    except (OSError, UnicodeDecodeError) as exc:
        ok = False
        print(f"❌ {args.exceptions}: не вдалося прочитати ({exc})")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
