"""Split resume sections into entry blocks and score bullets."""

from dataclasses import dataclass, field

from app.intelligence.resume.constants import ACTION_VERBS
from app.intelligence.resume.normalization import is_bullet_line, strip_bullet
from app.schemas.resume import ResumeBullet


@dataclass
class Block:
    header_lines: list[str] = field(default_factory=list)
    bullet_lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join([*self.header_lines, *self.bullet_lines])


def merge_wrapped_lines(lines: list[str]) -> list[str]:
    """Reattach obviously wrapped bullet lines without merging new headers."""

    result: list[str] = []
    for line in lines:
        if (
            line
            and result
            and is_bullet_line(result[-1])
            and not is_bullet_line(line)
            and _looks_like_continuation(line)
        ):
            result[-1] = f"{result[-1]} {line.strip()}"
        else:
            result.append(line)
    return result


def split_blocks(lines: list[str]) -> list[Block]:
    blocks: list[Block] = []
    header: list[str] = []
    bullets: list[str] = []
    has_bullets = False

    def flush() -> None:
        nonlocal header, bullets, has_bullets
        if not header and bullets and blocks:
            # Bullets with no header of their own continue the previous entry: a page
            # break or blank line split it.
            blocks[-1].bullet_lines.extend(bullets)
        elif header or bullets:
            blocks.append(Block(header_lines=header, bullet_lines=bullets))
        header = []
        bullets = []
        has_bullets = False

    for line in merge_wrapped_lines(lines):
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if is_bullet_line(stripped):
            bullets.append(strip_bullet(stripped))
            has_bullets = True
            continue
        if has_bullets:
            flush()
        header.append(stripped)

    flush()
    return blocks


def make_bullet(text: str) -> ResumeBullet:
    cleaned = strip_bullet(text).strip()
    words = cleaned.split()
    first_word = words[0].casefold().strip(".,:;()[]") if words else ""
    return ResumeBullet(
        text=cleaned,
        has_metric=any(char.isdigit() for char in cleaned),
        has_action_verb=first_word in ACTION_VERBS,
        word_count=len(words),
    )


def _looks_like_continuation(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped[0].islower() or stripped[0] in "([":
        return True
    return stripped.casefold().startswith(("and ", "with ", "using ", "including "))
