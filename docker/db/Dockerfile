# Multi-arch PostGIS built from source against Alpine's GEOS 3.14, so that ST_CoverageClean is available.
# The official postgis/postgis image is amd64 only (https://github.com/postgis/docker-postgis/issues/216), and the
# multi-arch ghcr.io/baosystems/postgis image is Debian based with GEOS 3.13, which lacks ST_CoverageClean.
# The base image digest, PostGIS version and source checksum are pinned so that upstream rebuilds cannot break CI
# (see HEA-1490). Modelled on https://github.com/postgis/docker-postgis (18-3.6/alpine).
# postgres:18-alpine (PostgreSQL 18.7, Alpine 3.24) multi-arch index digest
FROM postgres:18-alpine@sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71

ARG POSTGIS_VERSION=3.6.4
ARG POSTGIS_SHA256=ed8dc6679f1e06f7b113592b04cde2a7e00f1b1e681294c8ca2204058990cec6

RUN set -eux \
    && apk add --no-cache --virtual .fetch-deps ca-certificates openssl tar \
    && wget -O postgis.tar.gz "https://download.osgeo.org/postgis/source/postgis-${POSTGIS_VERSION}.tar.gz" \
    && echo "${POSTGIS_SHA256}  postgis.tar.gz" | sha256sum -c - \
    && mkdir -p /usr/src/postgis \
    && tar --extract --file postgis.tar.gz --directory /usr/src/postgis --strip-components 1 \
    && rm postgis.tar.gz \
    && apk add --no-cache --virtual .build-deps \
        $DOCKER_PG_LLVM_DEPS \
        autoconf automake build-base cunit file json-c-dev libtool libxml2-dev libxml2-utils \
        make pcre2-dev perl protobuf-c-dev \
        gdal-dev geos-dev proj-dev sfcgal-dev \
    && cd /usr/src/postgis \
    && ./autogen.sh \
    && ./configure --enable-lto --with-sfcgal \
    && make -j"$(nproc)" \
    && make install \
    && apk add --no-cache --virtual .postgis-rundeps gdal geos proj sfcgal json-c libstdc++ pcre2 protobuf-c \
    && cd / && rm -rf /usr/src/postgis \
    && apk del .fetch-deps .build-deps

COPY create_db.sh /docker-entrypoint-initdb.d/create_db.sh
