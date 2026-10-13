"""Check repository-relative documentation links and heading fragments."""

import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(([^\s)]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


def anchors(document: Path) -> set[str]:
    counts: Counter[str] = Counter()
    output: set[str] = set()
    for heading in HEADING.findall(document.read_text(encoding="utf-8")):
        slug = re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        count = counts[slug]
        counts[slug] += 1
        output.add(f"{slug}-{count}" if count else slug)
    return output


def main() -> None:
    documents = sorted(ROOT.glob("*.md")) + sorted((ROOT / "docs").rglob("*.md"))
    errors = []
    for source in documents:
        for link in LINK.findall(source.read_text(encoding="utf-8")):
            uri = urlsplit(link)
            if uri.scheme or uri.netloc:
                continue
            target = (
                (source.parent / unquote(uri.path)).resolve() if uri.path else source
            )
            if not target.is_relative_to(ROOT) or not target.exists():
                errors.append(
                    f"{source.relative_to(ROOT)} has an invalid target {link}"
                )
            elif (
                uri.fragment
                and target.suffix == ".md"
                and unquote(uri.fragment) not in anchors(target)
            ):
                errors.append(
                    f"{source.relative_to(ROOT)} has an invalid heading {link}"
                )
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Verified repository links in {len(documents)} Markdown documents.")


if __name__ == "__main__":
    main()
