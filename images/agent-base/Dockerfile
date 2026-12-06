# Basis für Agenten- und Probe-Container (Phase 3). Kali-Werkzeuge folgen in Phase 4.
FROM alpine@sha256:be2656061b536c1883c4034790e21d0a09c5aaaf51968b89368a3c0371ea2c9a
RUN apk add --no-cache python3 && adduser -D -u 10001 -h /work agent \
 && mkdir -p /opt/al/rw && chown 10001:10001 /opt/al/rw
COPY probe.py /opt/al/probe.py
USER 10001:10001
WORKDIR /work
CMD ["sleep", "infinity"]
