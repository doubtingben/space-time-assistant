FROM cloudflare/cloudflared:latest AS cloudflared

FROM alpine:3.21
COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/cloudflared
COPY --from=cloudflared /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

USER 65532:65532
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
