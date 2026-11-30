"""Write the T4 seeded-defect flag report; fail on a miss or a false positive."""

from __future__ import annotations

import argparse
from pathlib import Path

from cddw.review_cockpit.defect_corpus import load_corpus, render_markdown, run_corpus

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = ROOT / "eval" / "defects" / "corpus.json"
DEFAULT_OUT = ROOT / "eval" / "reports" / "p3-flags.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    report = run_corpus(load_corpus(args.corpus))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    corpus_label = (
        args.corpus.relative_to(ROOT).as_posix()
        if args.corpus.is_relative_to(ROOT)
        else args.corpus.as_posix()
    )
    args.out.write_text(render_markdown(report, corpus_label=corpus_label), encoding="utf-8")

    target = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    print(
        f"critical {report.critical_detected}/{report.critical_total} "
        f"({report.critical_rate}%), missed {len(report.missed)}, "
        f"false positives {len(report.false_positives)} -> {target}"
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
