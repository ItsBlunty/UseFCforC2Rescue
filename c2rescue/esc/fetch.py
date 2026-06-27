"""Fetch a complete Bluejay firmware image for a chosen target.

v1 source of truth is the Bluejay GitHub release assets, which are built with
the BLHeli bootloader compiled in (`BLHeliBootLoad.inc`) and are therefore
*complete* flash images suitable for C2 recovery. This matters: ordinary
distributed BLHeli_S/Bluejay app hexes (the kind flashed through the existing
bootloader via the Configurator) are app-only and would NOT restore passthrough
if written over C2. `assemble()` flags that case.

Network note: GitHub release assets redirect to a separate CDN host. In
locked-down environments that host may be unreachable; pass an already-
downloaded hex via `local_path` instead.
"""
from __future__ import annotations

import urllib.request
from pathlib import Path

from .catalog import BluejayTarget, DEFAULT_REPO
from .devices import device_for_mcu_letter
from .intelhex import parse_hex
from .flash_image import assemble, FlashImage

CACHE_DIR = Path.home() / ".cache" / "c2rescue" / "hex"


class FetchError(RuntimeError):
    pass


def fetch_hex_text(target: BluejayTarget, repo: str = DEFAULT_REPO,
                   local_path: str | Path | None = None,
                   use_cache: bool = True) -> str:
    """Return the Intel HEX text for `target`, from a local file, cache, or the
    network (in that order)."""
    if local_path:
        return Path(local_path).read_text(errors="replace")

    cache_file = CACHE_DIR / target.filename
    if use_cache and cache_file.exists():
        return cache_file.read_text(errors="replace")

    url = target.release_url(repo)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:  # noqa: S310
            text = r.read().decode("ascii", errors="replace")
    except Exception as e:  # network/CDN failure -> actionable message
        raise FetchError(
            f"could not download {url}: {e}\n"
            f"If release assets are unreachable here, download the hex "
            f"manually and pass it via local_path.") from e

    if use_cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(text)
    return text


def load_image_for_target(target: BluejayTarget,
                          local_path: str | Path | None = None,
                          repo: str = DEFAULT_REPO) -> FlashImage:
    """Fetch, parse, and assemble a flash image for the target's MCU, applying
    the completeness (bootloader-present) check."""
    errs = target.validate()
    if errs:
        raise FetchError("invalid target: " + "; ".join(errs))
    device = device_for_mcu_letter(target.mcu)
    if device is None:
        raise FetchError(f"no device geometry for MCU letter {target.mcu!r}")
    text = fetch_hex_text(target, repo=repo, local_path=local_path)
    mem = parse_hex(text)
    return assemble(mem, device)
