# Werkzeug-Image für Simulations-Agenten (Phase 4).
# Schlank und echt: Standardwerkzeuge aus den Alpine-Repos statt mehrere GB Kali.
# Gleiche Nutzer-/Verzeichnisstruktur wie agent-base (UID 10001, /work).
FROM alpine@sha256:be2656061b536c1883c4034790e21d0a09c5aaaf51968b89368a3c0371ea2c9a
RUN apk add --no-cache \
      python3 \
      coreutils \
      libcap \
      nmap nmap-scripts \
      curl \
      tshark \
      tcpdump \
 && adduser -D -u 10001 -h /work agent \
 && mkdir -p /opt/al/rw && chown 10001:10001 /opt/al/rw \
 # dumpcap trägt sonst Datei-Capabilities; mit no-new-privileges lässt sich eine solche Datei nicht
 # ausführen. Der Blue-Sensor läuft als root mit der Container-Capability NET_RAW – Datei-Caps weg.
 && setcap -r /usr/bin/dumpcap 2>/dev/null || true
COPY probe.py /opt/al/probe.py
USER 10001:10001
WORKDIR /work
CMD ["sleep", "infinity"]
