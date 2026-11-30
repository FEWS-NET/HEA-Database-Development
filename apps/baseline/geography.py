"""
Simplified display geographies for Livelihood Zone Baselines.

The stored `LivelihoodZoneBaseline.geography` is the authoritative boundary and is never modified. This module
populates `LivelihoodZoneBaseline.simplified_geography`, a display-only copy with far fewer vertices that is served
in the GeoJSON API response.

Neighbouring zones carry their own copies of their shared borders, which were often digitised separately and so do
not match exactly. Simplifying each polygon on its own makes those copies drift further apart, opening gaps and
overlaps along every shared border. Instead, the baselines are simplified together as a polygonal coverage:

1. Layering: baselines that genuinely overlap (an older and a newer vintage of the same area) can never be part of
   the same coverage, so they are sorted, newest first, into layers in which no two baselines overlap by more than
   `LAYER_OVERLAP_FRACTION` of the smaller one. Smaller overlaps are digitising slivers and stay in the same layer.
2. `ST_CoverageClean` per (country, layer) snaps nearly-matching borders together and gives each sliver overlap to
   exactly one zone, producing a valid coverage. It needs PostGIS compiled against GEOS 3.14.
3. `ST_CoverageSimplify` per (country, layer) simplifies each shared border once, so neighbours still meet exactly.

"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum

from django.db import DatabaseError, connection, transaction
from django.db.models.functions import Now

from .models import LivelihoodZone, LivelihoodZoneBaseline

logger = logging.getLogger(__name__)

# Tolerance in degrees (~220 m at the equator). Below what is visible at the country-level zoom used by the explorer,
# and removes about 80% of the vertices.
DEFAULT_SIMPLIFY_TOLERANCE = 0.002

# Overlaps larger than this fraction of the smaller baseline are treated as genuine stacking (different layers),
# smaller ones as digitising slivers (same layer, removed by ST_CoverageClean).
LAYER_OVERLAP_FRACTION = 0.01


class SimplifyStrategy(StrEnum):
    """
    Ways of simplifying the geographies, from the highest quality to the most widely supported.
    """

    COVERAGE_CLEAN = "coverage_clean"  # ST_CoverageClean then ST_CoverageSimplify (needs GEOS 3.14)
    COVERAGE = "coverage"  # ST_CoverageSimplify only (needs GEOS 3.12)
    PRESERVE_TOPOLOGY = "preserve_topology"  # ST_SimplifyPreserveTopology per polygon


@dataclass
class SimplifyResult:
    """
    Outcome of simplifying the Livelihood Zone Baseline geographies.
    """

    strategy: SimplifyStrategy | None = None
    tolerance: float = DEFAULT_SIMPLIFY_TOLERANCE
    baselines: int = 0
    layers: int = 0
    updated: int = 0
    cleared: int = 0
    failed_strategies: dict[str, str] = field(default_factory=dict)


def _table_names() -> dict[str, str]:
    """
    Return the database table names used in the SQL statements.
    """
    return {
        "baseline_table": connection.ops.quote_name(LivelihoodZoneBaseline._meta.db_table),
        "zone_table": connection.ops.quote_name(LivelihoodZone._meta.db_table),
    }


# The working set: every baseline with a geography, repaired where invalid (ST_MakeValid can return a
# GeometryCollection, so keep only the polygons).
WORKING_SET_SQL = """
    SELECT b.id,
           z.country_code AS country,
           b.reference_year_end_date AS reference_year_end_date,
           ST_CollectionExtract(ST_MakeValid(b.geography::geometry), 3) AS geom
    FROM {baseline_table} b
    JOIN {zone_table} z ON z.code = b.livelihood_zone_code
    WHERE b.geography IS NOT NULL
"""


def assign_layers(overlap_fraction: float = LAYER_OVERLAP_FRACTION) -> dict[int, int]:
    """
    Assign each Livelihood Zone Baseline with a geography to a layer, and return a dict of baseline id to layer.
    """
    tables = _table_names()
    with connection.cursor() as cursor:
        cursor.execute(f"""
            WITH g AS ({WORKING_SET_SQL.format(**tables)})
            SELECT id, country FROM g ORDER BY country, reference_year_end_date DESC, id
            """)
        baselines = cursor.fetchall()
        cursor.execute(
            f"""
            WITH g AS ({WORKING_SET_SQL.format(**tables)})
            SELECT a.id, b.id
            FROM g a
            JOIN g b ON a.country = b.country AND a.id < b.id AND ST_Intersects(a.geom, b.geom)
            WHERE ST_Area(ST_Intersection(a.geom, b.geom)) > %s * LEAST(ST_Area(a.geom), ST_Area(b.geom))
            """,
            [overlap_fraction],
        )
        overlaps = cursor.fetchall()

    neighbours = defaultdict(set)
    for a, b in overlaps:
        neighbours[a].add(b)
        neighbours[b].add(a)

    layers: dict[int, int] = {}
    members: dict[tuple[str, int], set[int]] = defaultdict(set)
    for baseline_id, country in baselines:
        layer = 0
        while members[(country, layer)] & neighbours[baseline_id]:
            layer += 1
        layers[baseline_id] = layer
        members[(country, layer)].add(baseline_id)
    return layers


def _simplified_sql(strategy: SimplifyStrategy) -> str:
    """
    Return a query yielding (id, geom) with the simplified geometry for every baseline in the layers table.

    The query expects the parameters `ids`, `layers` and `tolerance`.
    """
    working_set = f"""
        SELECT g.*, l.layer
        FROM ({WORKING_SET_SQL}) g
        JOIN unnest(%(ids)s::integer[], %(layers)s::integer[]) AS l(id, layer) ON l.id = g.id
    """
    if strategy == SimplifyStrategy.PRESERVE_TOPOLOGY:
        simplified = f"""
            SELECT id, geom AS raw, ST_SimplifyPreserveTopology(geom, %(tolerance)s) AS geom
            FROM ({working_set}) w
        """
    else:
        if strategy == SimplifyStrategy.COVERAGE_CLEAN:
            cleaned = f"""
                SELECT id, country, layer, geom AS raw,
                       ST_CoverageClean(geom) OVER (PARTITION BY country, layer) AS geom
                FROM ({working_set}) w
            """
        else:
            cleaned = f"SELECT id, country, layer, geom AS raw, geom FROM ({working_set}) w"
        simplified = f"""
            SELECT id, raw, ST_CoverageSimplify(geom, %(tolerance)s) OVER (PARTITION BY country, layer) AS geom
            FROM ({cleaned}) c
        """
    # Never lose a baseline: if the coverage functions return nothing for a polygon, simplify it on its own.
    # The coverage functions return SRID 0, so restore the SRID of the input, otherwise the comparison with the
    # stored simplified geography always reports a change.
    return f"""
        SELECT id,
               ST_SetSRID(ST_Multi(ST_CollectionExtract(
                   CASE WHEN geom IS NULL OR ST_IsEmpty(geom)
                        THEN ST_SimplifyPreserveTopology(raw, %(tolerance)s)
                        ELSE geom
                   END, 3)), ST_SRID(raw)) AS geom
        FROM ({simplified}) s
    """


def _apply_strategy(strategy: SimplifyStrategy, layers: dict[int, int], tolerance: float) -> int:
    """
    Store the simplified geographies produced by `strategy`, and return the number of baselines that changed.

    Only baselines whose simplified geography actually changes are updated, and their `modified` timestamp is
    bumped so that the API's ETag and Last-Modified headers change too.
    """
    tables = _table_names()
    sql = f"""
        UPDATE {tables["baseline_table"]} b
        SET simplified_geography = s.geom::geography, modified = statement_timestamp()
        FROM ({_simplified_sql(strategy).format(**tables)}) s
        WHERE b.id = s.id
          AND (b.simplified_geography IS NULL
               OR ST_AsEWKB(b.simplified_geography::geometry) <> ST_AsEWKB(s.geom))
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, {"ids": list(layers), "layers": list(layers.values()), "tolerance": tolerance})
        return cursor.rowcount


def simplify_livelihood_zone_baseline_geographies(
    tolerance: float = DEFAULT_SIMPLIFY_TOLERANCE,
    strategies: list[SimplifyStrategy] | None = None,
) -> SimplifyResult:
    """
    Populate `simplified_geography` for every Livelihood Zone Baseline from its `geography`.

    All baselines are processed together, because shared borders can only be simplified consistently when every
    neighbour is present. The strategies are tried in order, each in its own savepoint, and the first that succeeds
    is used for every baseline. Baselines without a geography have their simplified geography cleared.
    """
    result = SimplifyResult(tolerance=tolerance)
    strategies = strategies or list(SimplifyStrategy)
    with transaction.atomic():
        layers = assign_layers()
        result.baselines = len(layers)
        result.layers = len(set(layers.values()))
        if layers:
            for strategy in strategies:
                try:
                    with transaction.atomic():
                        result.updated = _apply_strategy(strategy, layers, tolerance)
                except DatabaseError as e:
                    logger.warning("Cannot simplify geographies using %s: %s", strategy, e)
                    result.failed_strategies[strategy] = str(e)
                else:
                    result.strategy = strategy
                    break
            else:
                raise DatabaseError(f"No simplification strategy succeeded: {result.failed_strategies}")
        result.cleared = LivelihoodZoneBaseline.objects.filter(
            geography__isnull=True, simplified_geography__isnull=False
        ).update(simplified_geography=None, modified=Now())
    return result
