# syntax=docker/dockerfile:1
FROM eclipse-temurin:21-jdk-noble

LABEL org.opencontainers.image.source="https://github.com/dellis7/docker-mythofgrit"
LABEL org.opencontainers.image.description="Myth of Grit Minecraft server with startup updates"

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 99 --gid 100 --home-dir /data --create-home minecraft

COPY mog.py /opt/mog.py
COPY --chmod=755 launch.sh /launch.sh
RUN sed -i 's/\r$//' /launch.sh

ENV HOME=/data
USER 99:100
WORKDIR /data
VOLUME /data
EXPOSE 25565/tcp
CMD ["/launch.sh"]
