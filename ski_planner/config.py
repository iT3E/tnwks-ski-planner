"""Settings, from the environment."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time, timedelta
from pathlib import Path

from ski_planner.backcountry.view import Settings as Avalanche
from ski_planner.backcountry.view import settings as avalanche_of

DEFAULT_ROUTER = "http://router.ski-planner.svc.cluster.local:8002/route"
# The design asks for the hour of the trip and names none (section 4.1.4).
DEFAULT_DEPART = "06:00"
# Each read is about 130 of the 10,000 calls a day that Open-Meteo permits, and
# a model has a new run every 6 hours. A shorter interval gives nothing new.
MIN_INTERVAL = timedelta(hours=1)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    results_dir: Path
    interval: timedelta | None  # None: run one time
    router_url: str
    depart: time
    contact: str
    version: str
    log_level: str
    port: int
    assets_dir: Path
    # A folder with samples, for the preview site only. None: the real site.
    preview_dir: Path | None = None
    # Empty: no database, and nothing is stored. Not in the text of the object,
    # because the address holds a password.
    database_uri: str = field(default="", repr=False)
    # Empty: no backcountry places. The list is private to the group, so it is
    # a file outside the image.
    places_file: Path | None = None
    # The five votes of each place for the cautions, in places.json. Off, unless it
    # has the exact word "on".
    place_votes: bool = False
    # The avalanche part. Off, unless both of its settings have the exact word "on".
    avalanche: Avalanche = field(default_factory=Avalanche)
    # The forecast zones to read, with their published names.
    avalanche_zones: tuple[str, ...] = field(default=(), repr=False)
    # The join of the places with the zones (docs/zone-join.md). Each file is private, or it is
    # large, so it is outside the image. The collector and the page both read them, again each time.
    # Without one of these settings there is no join.
    areas_file: Path | None = None
    elevation_list: Path | None = None
    # Each zone that the maps must have, as our ID of the center and the published name.
    map_zones: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    # Invented places for the backcountry screen, to try it on the dev site. Only the value
    # "on" counts.
    backcountry_sample: bool = False

    @property
    def joins_zones(self) -> bool:
        return bool(
            self.avalanche.on
            and self.database_uri
            and self.places_file
            and self.areas_file
            and self.elevation_list
            and self.map_zones
        )


def _sample(env: Mapping[str, str]) -> bool:
    """True for the value "on". Ends the start when a setting for real data is there too."""
    if env.get("BACKCOUNTRY_SAMPLE") != "on":
        return False
    real = [
        *(k for k in ("AVALANCHE_DATA", "TERRAIN_CLASS", "PLACE_VOTES") if env.get(k) == "on"),
        *(k for k in ("AVALANCHE_ZONES", "DATABASE_URI", "PLACES_FILE") if env.get(k)),
    ]
    if real:
        raise ConfigError("BACKCOUNTRY_SAMPLE is on, and it does not go with " + ", ".join(real))
    return True


def load(env: Mapping[str, str] = os.environ) -> Config:
    folder = Path(env.get("RESULTS_DIR") or "/results")
    if not folder.is_dir():
        raise ConfigError("RESULTS_DIR is not a folder")
    try:
        minutes = int(env.get("INTERVAL_MINUTES") or 0)
    except ValueError:
        raise ConfigError("INTERVAL_MINUTES is not a whole number") from None
    interval = timedelta(minutes=minutes) if minutes else None
    if interval is not None and interval < MIN_INTERVAL:
        raise ConfigError("INTERVAL_MINUTES is less than 60")
    try:
        depart = time.fromisoformat(env.get("DEPART_AT") or DEFAULT_DEPART)
    except ValueError:
        raise ConfigError("DEPART_AT is not a time like 06:00") from None
    level = (env.get("LOG_LEVEL") or "INFO").upper()
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        raise ConfigError("LOG_LEVEL is not DEBUG, INFO, WARNING or ERROR")
    try:
        port = int(env.get("PORT") or 8080)
    except ValueError:
        raise ConfigError("PORT is not a whole number") from None
    preview = Path(env["PREVIEW_DIR"]) if env.get("PREVIEW_DIR") else None
    if preview and not all((preview / f).is_file() for f in ("results.json", "drives.json")):
        raise ConfigError("PREVIEW_DIR has no results.json and drives.json")
    return Config(
        results_dir=folder,
        interval=interval,
        router_url=env.get("ROUTER_URL") or DEFAULT_ROUTER,
        depart=depart.replace(second=0, microsecond=0, tzinfo=None),
        contact=env.get("CONTACT") or "",
        version=env.get("APP_VERSION") or "0",
        log_level=level,
        port=port,
        assets_dir=Path(env.get("ASSETS_DIR") or "/app/assets"),
        preview_dir=preview,
        database_uri=(env.get("DATABASE_URI") or "").strip(),
        places_file=Path(env["PLACES_FILE"]) if env.get("PLACES_FILE") else None,
        place_votes=env.get("PLACE_VOTES") == "on",
        avalanche=avalanche_of(env),
        backcountry_sample=_sample(env),
        avalanche_zones=tuple(
            sorted({z.strip() for z in (env.get("AVALANCHE_ZONES") or "").split(";")} - {""})
        ),
        areas_file=Path(env["AREAS_FILE"]) if env.get("AREAS_FILE") else None,
        elevation_list=Path(env["ELEVATION_LIST"]) if env.get("ELEVATION_LIST") else None,
        map_zones=tuple(
            sorted(
                (center.strip(), name.strip())
                for text in (env.get("AVALANCHE_MAP_ZONES") or "").split(";")
                if text.strip()
                for center, _, name in [text.partition("/")]
            )
        ),
    )
