"""The catalog of sites (docs/PHASE5.md, design 2): the cards of the first screen.

``catalog.yaml`` of a scenario directory holds the words of the cards (title, summary,
what to watch, the speed to start at) and names a scenario file for each. The physical
settings are in the scenario files only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CATALOG_FILE = "catalog.yaml"
# Speeds that a card may start at (times real time); those of a session without "max".
CARD_SPEEDS: tuple[float, ...] = (1.0, 5.0, 20.0, 60.0)
MAX_CATALOG_BYTES = 64 * 1024

Text = Annotated[str, Field(min_length=1, max_length=200)]


class CatalogError(ValueError):
    """The catalog file cannot be read; the message names the field."""


class SiteCard(BaseModel):
    """One card: a scenario file and the words that go with it."""

    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
    scenario: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.yaml$")]
    title: Text
    summary: Text
    watch: Annotated[list[Text], Field(max_length=5)] = []
    speed: float = 20.0

    @model_validator(mode="after")
    def _check(self) -> SiteCard:
        if self.speed not in CARD_SPEEDS:
            raise ValueError(f"speed is one of {list(CARD_SPEEDS)}")
        if self.scenario == CATALOG_FILE:
            raise ValueError("scenario: the catalog is not a scenario")
        return self


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sites: list[SiteCard] = []

    @model_validator(mode="after")
    def _check(self) -> Catalog:
        ids = [site.id for site in self.sites]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise ValueError(f"sites: duplicate id {twice}")
        return self

    def site(self, site_id: str) -> SiteCard | None:
        return next((site for site in self.sites if site.id == site_id), None)


def scenario_files(directory: Path) -> list[Path]:
    """The scenario files of a directory in name order (the catalog is not one)."""
    return [path for path in sorted(directory.glob("*.yaml")) if path.name != CATALOG_FILE]


def load_catalog(directory: str | Path) -> Catalog:
    """The catalog of a scenario directory; an empty one where there is no file."""
    path = Path(directory) / CATALOG_FILE
    if not path.is_file():
        return Catalog()
    if path.stat().st_size > MAX_CATALOG_BYTES:
        raise CatalogError(f"{path}: larger than {MAX_CATALOG_BYTES} bytes")
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Catalog.model_validate(data or {})
    except yaml.YAMLError as error:
        raise CatalogError(f"{path}: {error}") from error
    except ValidationError as error:
        where = "; ".join(
            ".".join(str(part) for part in e["loc"]) + ": " + e["msg"] for e in error.errors()
        )
        raise CatalogError(f"{path}: {where}") from error


def find_cards(directories: list[Path]) -> list[tuple[SiteCard, Path]]:
    """The cards of the catalogs of several scenario directories, each with the path
    of its scenario file. A card of an earlier directory hides one with the same id."""
    out: list[tuple[SiteCard, Path]] = []
    seen: set[str] = set()
    for directory in directories:
        for card in load_catalog(directory).sites:
            if card.id not in seen:
                seen.add(card.id)
                out.append((card, Path(directory) / card.scenario))
    return out
