"""URL extraction shared by contact and project parsing."""

import re

from app.schemas.resume import Link

URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s|,;]+"
    r"|(?:linkedin\.com|github\.com|gitlab\.com)/[^\s|,;]+",
    re.IGNORECASE,
)


def extract_links(text: str) -> list[Link]:
    links: list[Link] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;)]}")
        if url.casefold().startswith("www."):
            url = f"https://{url}"
        elif not url.casefold().startswith(("http://", "https://")):
            url = f"https://{url}"
        if url in seen:
            continue
        seen.add(url)
        lower = url.casefold()
        if "linkedin.com" in lower:
            label = "LinkedIn"
        elif "github.com" in lower:
            label = "GitHub"
        elif "gitlab.com" in lower:
            label = "GitLab"
        else:
            label = "Website"
        links.append(Link(label=label, url=url))
    return links
