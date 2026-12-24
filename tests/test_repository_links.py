"""Regression for the official SAV Imports repository and download paths."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
import program_updater as updater
import finished_catalog as catalog


class RepositoryLinks(unittest.TestCase):
    def test_exact_account(self):
        owner = '01010011011000010111011001101001'
        self.assertEqual(updater.OWNER, owner)
        self.assertEqual(catalog.OWNER, owner)
        self.assertEqual(updater.RELEASE_API, f'https://api.github.com/repos/{owner}/SAV-Imports/releases/latest')
        self.assertEqual(updater.RELEASE_PAGE, f'https://github.com/{owner}/SAV-Imports/releases')
        self.assertEqual(catalog.PROGRAM_RELEASES, updater.RELEASE_PAGE)
        self.assertEqual(catalog.CATALOG_URL, f'https://raw.githubusercontent.com/{owner}/SAV-Imports-Vehicles/main/catalog.json')
        self.assertEqual(catalog.VEHICLE_RELEASES, f'https://github.com/{owner}/SAV-Imports-Vehicles/releases')
        self.assertEqual(catalog.RAW_PREFIX, f'/{owner}/SAV-Imports-Vehicles/main/')
        self.assertEqual(catalog.RELEASE_PREFIX, f'/{owner}/SAV-Imports-Vehicles/releases/download/')


if __name__ == '__main__':
    unittest.main()
