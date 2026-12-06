# Zone-A-Proxy: einziger Weg ins Internet, nur HTTPS zu freigegebenen Domains (Entscheidung E5).
FROM alpine@sha256:be2656061b536c1883c4034790e21d0a09c5aaaf51968b89368a3c0371ea2c9a
RUN apk add --no-cache tinyproxy
COPY tinyproxy.conf /etc/al-proxy/tinyproxy.conf
COPY allowlist /etc/al-proxy/allowlist
USER 65534:65534
EXPOSE 8888
CMD ["tinyproxy", "-d", "-c", "/etc/al-proxy/tinyproxy.conf"]
