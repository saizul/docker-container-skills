FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl tini && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --chown=node:node . .
COPY docker-entrypoint.sh /usr/local/bin/
USER node
ENTRYPOINT ["tini", "--", "docker-entrypoint.sh"]
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD curl -fsS http://localhost:3000/healthz || exit 1
CMD ["node", "server.js"]
