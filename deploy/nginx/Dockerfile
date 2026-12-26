# syntax=docker/dockerfile:1
# AnyBot entrypoint image: builds the PWA bundle and serves it with Nginx,
# proxying /api/ to the backend with SSE buffering disabled.
# Build context is the repository root:
#   docker build -f deploy/nginx/Dockerfile .

FROM node:22-alpine AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS runtime

COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx/docker-entrypoint.sh /usr/local/bin/anybot-nginx-entrypoint.sh
COPY --from=frontend-build /frontend/dist /usr/share/nginx/html

# Run as the unprivileged nginx user (uid 101): pid and temp files live in /tmp,
# and the image listens on port 80 only inside the container network.
RUN chmod 0755 /usr/local/bin/anybot-nginx-entrypoint.sh \
    && rm -f /etc/nginx/conf.d/default.conf \
    && chown -R nginx:nginx /usr/share/nginx/html /var/cache/nginx /tmp

USER nginx
EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
  CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1

ENTRYPOINT ["/usr/local/bin/anybot-nginx-entrypoint.sh"]
