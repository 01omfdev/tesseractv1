"""P4-02 live run — write sentinel cells into a temporary copy of the buyer model.

A value that parses as a finite ``Decimal`` is written as a number; anything
else is written as a label. The template is copied, never opened for writing,
and the script fails if the template's hash moved or the copy differs
structurally from the template outside the cells it wrote.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cddw.report_composer.buyer_model import BuyerModelError, CellWrite, write_cells


def _number_or_text(text: str) -> Decimal | str:
    try:
        number = Decimal(text)
    except InvalidOperation:
        return text
    return number if number.is_finite() else text


def _cell_write(text: str) -> CellWrite:
    target, separator, value = text.partition("=")
    if not separator or not target:
        raise argparse.ArgumentTypeError(f"--set expects TARGET=VALUE, got {text!r}")
    return CellWrite(target, _number_or_text(value))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--set",
        dest="cells",
        action="append",
        type=_cell_write,
        required=True,
        metavar="TARGET=VALUE",
    )
    arguments = parser.parse_args(argv)

    before = _sha256(arguments.template) if arguments.template.is_file() else None
    try:
        receipt = write_cells(arguments.template, arguments.out, arguments.cells)
    except BuyerModelError as error:
        print(f"refused: {error}")
        return 1

    print(f"template: {receipt.template_basename} sha256 {receipt.template_sha256}")
    print(f"output: {receipt.output_basename} sha256 {receipt.output_sha256}")
    print(f"targets: {len(receipt.targets)}")
    for target in receipt.targets:
        print(f"  {target}")
    print(f"fidelity differences: {len(receipt.fidelity_differences)}")
    for difference in receipt.fidelity_differences:
        print(f"  {difference.text}")
    if before is not None and _sha256(arguments.template) != before:
        print("the template changed during the run")
        return 1
    return 0 if not receipt.fidelity_differences else 1


if __name__ == "__main__":
    sys.exit(main())
