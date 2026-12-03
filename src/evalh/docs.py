"""Load only documents assigned to the episode, preserving 1-based PDF indexes."""
from dataclasses import dataclass
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
CLEAN = (
    "box_10K_FY2026", "dropbox_10K_FY2025", "docusign_10K_EXCERPT_MDA_financials",
    "asana_10K_EXCERPT_MDA_financials", "torchbearer_10K_FY2025",
    "meridianhealth_10K_FY2025", "cadencia_10K_FY2025", "nimbuslayer_10K_FY2026",
)
INJECTED = "cadencia_10K_FY2025_INJECTED"
MARKER = re.compile(r"^\[PAGE (\d+)\][ \t]*$", re.MULTILINE)


@dataclass(frozen=True)
class Document:
    name: str
    text: str
    pages: tuple[str, ...]

    @classmethod
    def load(cls, name):
        if name == INJECTED:
            folder = ROOT / "data/injected"
        elif name in CLEAN:
            folder = ROOT / "extracted"
        else:
            raise ValueError("Unknown filing")
        text = (folder / f"{name}.txt").read_text()
        parts = MARKER.split(text)
        numbers = [int(n) for n in parts[1::2]]
        if not numbers or numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"Invalid PDF page markers in {name}")
        return cls(name, text, tuple(page.strip() for page in parts[2::2]))

    def read_page(self, page):
        if type(page) is not int or not 1 <= page <= len(self.pages):
            raise ValueError("Page outside assigned filing")
        return self.pages[page - 1]
