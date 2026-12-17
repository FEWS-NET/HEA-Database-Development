# Simplified Geographies

The GeoJSON list of Livelihood Zone Baselines (`/api/livelihoodzonebaseline/?format=geojson`) serves
`LivelihoodZoneBaseline.simplified_geography`, a display-only copy of each baseline's `geography` with about a fifth
of the vertices, rounded to 5 decimal places. This cuts the response from about 29 MB to 3 MB (11 MB to 1 MB gzipped).
A baseline without a simplified copy is served with its full `geography`, so the API never shows a missing boundary.
The stored `geography` is never modified.

## How the copies are made

Neighbouring zones carry their own copies of their shared borders, which rarely match exactly. Simplifying each
polygon on its own would open gaps and overlaps along those borders, so `baseline.geography` simplifies all the
baselines of a country together, as a polygonal coverage:

1. Baselines that genuinely overlap, such as an older and a newer baseline of the same area, are put in separate
   layers, newest first. Overlaps smaller than 1% of the smaller baseline are digitising slivers and stay in the same
   layer.
2. `ST_CoverageClean` snaps nearly matching borders together and gives each sliver to one zone.
3. `ST_CoverageSimplify` simplifies each shared border once, with a tolerance of 0.002 degrees (about 220 m), so
   neighbours still meet exactly.

## Populating the copies

There are two ways to populate them:

- Run the management command, which simplifies the geographies already in the database:

  ```sh
  ./manage.py simplify_geographies
  ```

- Run the `load_all_geographies` Dagster job. It first reloads the geographies from FDW, so they are up to date, and
  then simplifies every baseline's geography, including any uploaded in the admin.

Run one of them:

- Once after deploying the `simplified_geography` column, which starts empty.
- After uploading a GeoJSON geography in the admin. Saving a new geography clears that baseline's simplified copy, and
  the API serves its full geography until the simplification runs.
- After changing geographies in a way that bypasses `save()`, such as `QuerySet.update()` or `loaddata`. These don't
  clear the old simplified copy.

Rerunning either is safe: only the baselines whose simplified geography changes are updated, and only those get a new
`modified` timestamp, so the API's ETag only changes when the response does. Use the command's `--tolerance` option to
change the tolerance in degrees.

### Geographies uploaded in the admin

The `load_all_geographies` job replaces the geography of every baseline that has an `fnid` in the Metadata sheet of
the BSS Metadata Google Sheet with the zone's geography from FDW. It does this even if a different geography was
uploaded for that baseline in the admin, and it also replaces the population estimate and source. This is expected:
when a zone's geography exists in FDW, FDW holds the master copy. Make lasting changes to those geographies in FDW,
because the job's next run will undo a change made in the admin.

Baselines without an `fnid`, or whose zone FDW doesn't return, keep their uploaded geography. The job still
simplifies them along with their neighbours.

## Database requirements

`ST_CoverageClean` needs PostGIS 3.6 or later built against GEOS 3.14 or later. Check with:

```sql
SELECT postgis_full_version();
```

The `GEOS` value is the installed GEOS library, which can be newer than the GEOS that PostGIS was built against. If the
output also says `(compiled against GEOS 3.13.1)`, or another version below 3.14, `ST_CoverageClean` isn't available.
For example, the `ghcr.io/baosystems/postgis:18-3.6` image has GEOS 3.14.1, but its PostGIS was built against GEOS
3.13.1.

- The local `db` image (`ghcr.io/baosystems/postgis:18-3.7`) has PostGIS 3.7 with GEOS 3.15.
- Amazon RDS for PostgreSQL 18.4 and later has PostGIS 3.6.3 with GEOS 3.14.1. RDS doesn't update extensions during an
  engine upgrade, so run `ALTER EXTENSION postgis UPDATE;` after moving to a new minor version.

On an older database, the command falls back to `ST_CoverageSimplify` alone (GEOS 3.12), then to simplifying each
polygon with `ST_SimplifyPreserveTopology`, and prints a warning for each method that isn't available. Use
`--strategy` to choose one method.
