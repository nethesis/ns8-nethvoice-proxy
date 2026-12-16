FROM debian:13-slim

LABEL maintainer="Giovanni Tommasini <giovanni.tommasini@evoseed.io>"

ENV REFRESHED_AT 2024-04-24
ENV TZ="Europe/Rome"

ENV DEBIAN_FRONTEND="noninteractive"
# Exact package version, for the same image on every build. The repository
# keeps only the latest release: bump this when the build cannot find it.
ENV KAMAILIO_VERSION="6.0.9+bpo13"

RUN apt-get update && apt-get install --no-install-recommends --assume-yes ca-certificates gnupg wget && rm -rf /var/lib/apt/lists/*
RUN wget -O- https://deb.kamailio.org/kamailiodebkey.gpg | gpg --dearmor -o /usr/share/keyrings/kamailio.gpg
RUN echo "deb [signed-by=/usr/share/keyrings/kamailio.gpg] https://deb.kamailio.org/kamailio60 trixie main" > /etc/apt/sources.list.d/kamailio.list
RUN apt-get update && apt-get install --no-install-recommends --assume-yes \
    kamailio=${KAMAILIO_VERSION} \
    kamailio-extra-modules=${KAMAILIO_VERSION} \
    kamailio-json-modules=${KAMAILIO_VERSION} \
    kamailio-postgres-modules=${KAMAILIO_VERSION} \
    kamailio-redis-modules=${KAMAILIO_VERSION} \
    kamailio-tls-modules=${KAMAILIO_VERSION} \
    kamailio-utils-modules=${KAMAILIO_VERSION} \
    gettext-base \
    procps && \
    rm -rf /var/lib/apt/lists/* && \
    kamailio -v | head -n 1

COPY ./config /etc/kamailio/
COPY ./bootstrap.sh /etc/kamailio/bootstrap.sh
RUN chmod a+x /etc/kamailio/bootstrap.sh

ENTRYPOINT ["/etc/kamailio/bootstrap.sh"]
