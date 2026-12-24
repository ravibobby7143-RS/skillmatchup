"""The README as PyPI shows it: PyPI knows no relative links, no Mermaid diagrams and no GitHub notes. The package gets
a copy with full addresses, fixed to the tag of its version. README.md itself stays as it is. No third-party plugin."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from hatchling.metadata.plugin.interface import MetadataHookInterface

REPO = "ravibobby7143-RS/skillmatchup"


def for_pypi(text: str, version: str) -> str:
    page = f"https://github.com/{REPO}"

    def full(m: re.Match[str]) -> str:
        image, target = m[1] or "", m[2]
        if re.match(r"[a-z]+:", target):
            return m[0]
        if target.startswith("#"):
            return f"]({page}{target})"
        base = f"https://raw.githubusercontent.com/{REPO}/v{version}" if image else f"{page}/blob/v{version}"
        return f"{image or ']'}({base}/{target})"

    text = re.sub(r"```mermaid\n.*?```", f"[See the diagram on GitHub]({page}#how-it-works).", text, flags=re.S)
    text = re.sub(r"^> \[!(\w)(\w+)\]$", lambda m: f"> **{m[1]}{m[2].lower()}**\n>", text, flags=re.M)
    text = re.sub(r"<!--.*?-->\n?", "", text, flags=re.S)
    return re.sub(r"(?:(!\[[^\]]*\])|\])\(([^)\s]+)\)", full, text)


class CustomMetadataHook(MetadataHookInterface):
    def update(self, metadata: dict[str, Any]) -> None:
        text = (Path(self.root) / "README.md").read_text(encoding="utf-8")
        metadata["readme"] = {"content-type": "text/markdown", "text": for_pypi(text, metadata["version"])}
