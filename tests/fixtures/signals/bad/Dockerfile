FROM node:22-alpine
WORKDIR /app
COPY . .
RUN npm ci
COPY docker-entrypoint.sh /usr/local/bin/
ENTRYPOINT ["docker-entrypoint.sh"]
HEALTHCHECK CMD curl http://localhost:3000/health
CMD ["npm", "start"]
