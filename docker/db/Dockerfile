# Use a third party multicarch base image for compatibility with both ARM and AMD architectures
# until PostGIS fix https://github.com/postgis/docker-postgis/issues/216
# 18-3.7 uses the PGDG PostGIS package built against GEOS 3.15, and ST_CoverageClean needs GEOS 3.14 or later (HEA-1312)
FROM ghcr.io/baosystems/postgis:18-3.7@sha256:4e09ee9b81870d51a3e87df204749631eb2c2f36e71711b65ad4a3d532b1dbd5

COPY create_db.sh /docker-entrypoint-initdb.d/create_db.sh
