# Production image: build the static bundle, then serve it from nginx.
# The dev server is only for `npm run dev`; shipping it means unminified
# modules, a websocket dependency and source maps over the wire.
FROM node:20-alpine AS build

WORKDIR /app

# Copy the manifests first so a source-only change does not reinstall modules.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# The API base URL is baked in at build time (`import.meta.env`), not read at
# runtime. The default is relative, so nginx can proxy it and the browser never
# makes a cross-origin request.
ARG VITE_API_BASE_URL=/api/v1
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

# `vite.config.ts` enables source maps for debugging; a production image should
# not ship them, since they expose the original sources.
RUN npm run build -- --sourcemap false


FROM nginx:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
    CMD wget -q --spider http://localhost/ || exit 1
