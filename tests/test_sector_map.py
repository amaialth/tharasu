"""Every stock the scanner can pick has a sector, so concentration and the
learning insights stop lumping a dozen industries together as "Other"."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _list_literal(path: Path, name: str) -> list[str]:
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            if isinstance(node.value, ast.List):
                return [e.value for e in node.value.elts]
    raise AssertionError(f"{name} not found in {path}")


def _sector_map() -> dict[str, list[str]]:
    tree = ast.parse((ROOT / "backend" / "cyclical.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SECTOR_MAP" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("SECTOR_MAP not found")


class SectorMapTests(unittest.TestCase):
    def test_every_universe_stock_has_a_sector(self):
        from backend.sector_map import EXTRA_TICKER_TO_SECTOR

        scanner = ROOT / "backend" / "scanner.py"
        universe = (_list_literal(scanner, "NIFTY_50") + _list_literal(scanner, "NIFTY_NEXT_50")
                    + _list_literal(scanner, "BSE_ADDITIONAL"))
        known = set(EXTRA_TICKER_TO_SECTOR) | {t for ts in _sector_map().values() for t in ts}
        missing = sorted(set(universe) - known)
        self.assertEqual(missing, [], f"no sector for: {missing}")

    def test_heatmap_sectors_keep_their_names(self):
        from backend.sector_map import EXTRA_TICKER_TO_SECTOR

        clashes = {t: (s, EXTRA_TICKER_TO_SECTOR[t]) for s, ts in _sector_map().items() for t in ts
                   if t in EXTRA_TICKER_TO_SECTOR and EXTRA_TICKER_TO_SECTOR[t] != s}
        self.assertEqual(clashes, {})


if __name__ == "__main__":
    unittest.main()
