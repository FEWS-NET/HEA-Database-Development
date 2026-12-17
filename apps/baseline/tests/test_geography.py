import datetime

from django.contrib.gis.geos import MultiPolygon, Polygon
from django.test import TestCase

from baseline.geography import (
    SimplifyStrategy,
    simplify_livelihood_zone_baseline_geographies,
)
from baseline.models import LivelihoodZoneBaseline

from .factories import LivelihoodZoneBaselineFactory, LivelihoodZoneFactory


def zigzag_rectangle(x_min: float, x_max: float) -> MultiPolygon:
    """
    Return a 1 degree high rectangle whose left and right edges carry 200 tiny zigzags.

    The zigzags stand in for densely digitised borders and are far smaller than the simplification tolerance.
    """
    right = [(x_max + (0.0001 if i % 2 else 0), i / 200) for i in range(201)]
    left = [(x_min + (0.0001 if i % 2 else 0), 1 - i / 200) for i in range(201)]
    return MultiPolygon(Polygon([*right, *left, right[0]]), srid=4326)


class SimplifyGeographiesTestCase(TestCase):
    """
    Tests for the layered clean + coverage simplify of Livelihood Zone Baseline geographies (HEA-1312).
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create two current neighbours with a sliver overlap, and an older baseline stacked on top of both.
        """
        cls.west = LivelihoodZoneBaselineFactory(
            reference_year_end_date=datetime.date(2020, 9, 30), geography=zigzag_rectangle(0, 1)
        )
        country = cls.west.livelihood_zone.country
        # Overlaps the west zone by a 0.001 degree sliver, as when a shared border is digitised twice
        cls.east = LivelihoodZoneBaselineFactory(
            livelihood_zone=LivelihoodZoneFactory(country=country),
            reference_year_end_date=datetime.date(2020, 9, 30),
            geography=zigzag_rectangle(0.999, 2),
        )
        cls.older = LivelihoodZoneBaselineFactory(
            livelihood_zone=LivelihoodZoneFactory(country=country),
            reference_year_end_date=datetime.date(2010, 9, 30),
            geography=zigzag_rectangle(0.5, 1.5),
        )

    def simplified(self, baseline: LivelihoodZoneBaseline) -> MultiPolygon:
        """
        Return the stored simplified geography of `baseline`.
        """
        return LivelihoodZoneBaseline.objects.get(pk=baseline.pk).simplified_geography

    def test_neighbours_share_a_simplified_border(self):
        """
        Neighbours no longer overlap, still touch, and lose most of their vertices.
        """
        simplify_livelihood_zone_baseline_geographies()
        west, east = self.simplified(self.west), self.simplified(self.east)
        self.assertAlmostEqual(west.intersection(east).area, 0)
        self.assertTrue(west.touches(east))
        self.assertLess(west.num_coords, self.west.geography.num_coords / 10)

    def test_stacked_baseline_is_kept(self):
        """
        Cleaning does not give an older baseline's area to the newer baselines stacked on it.
        """
        simplify_livelihood_zone_baseline_geographies()
        self.assertGreater(self.simplified(self.older).area, 0.99 * self.older.geography.area)

    def test_fallback_strategies(self):
        """
        Each fallback, used when the database lacks the newer coverage functions, simplifies every baseline.
        """
        for strategy in (SimplifyStrategy.COVERAGE, SimplifyStrategy.PRESERVE_TOPOLOGY):
            with self.subTest(strategy=strategy):
                LivelihoodZoneBaseline.objects.update(simplified_geography=None)
                result = simplify_livelihood_zone_baseline_geographies(strategies=[strategy])
                self.assertEqual(result.strategy, strategy)
                self.assertFalse(
                    LivelihoodZoneBaseline.objects.filter(
                        geography__isnull=False, simplified_geography__isnull=True
                    ).exists()
                )

    def test_rerun_changes_nothing(self):
        """
        Rerunning with unchanged geographies updates nothing, so the API's ETag and Last-Modified stay the same.
        """
        simplify_livelihood_zone_baseline_geographies()
        modified = LivelihoodZoneBaseline.objects.get(pk=self.west.pk).modified
        self.assertEqual(simplify_livelihood_zone_baseline_geographies().updated, 0)
        self.assertEqual(LivelihoodZoneBaseline.objects.get(pk=self.west.pk).modified, modified)

    def test_changed_geography_clears_simplified(self):
        """
        Saving a new geography clears the stale simplified copy, while saving other changes keeps it.
        """
        simplify_livelihood_zone_baseline_geographies()
        baseline = LivelihoodZoneBaseline.objects.get(pk=self.west.pk)
        baseline.save()
        self.assertIsNotNone(self.simplified(self.west))
        baseline.geography = zigzag_rectangle(0, 0.5)
        baseline.save(update_fields=["geography"])
        self.assertIsNone(self.simplified(self.west))
