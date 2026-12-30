# Builds the frontend and serves it with Caddy. The build context is the repository root.
FROM node:22-alpine AS build
WORKDIR /web
# One lockfile for the npm workspaces (frontend, desktop); only the frontend's packages are installed.
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/
COPY desktop/package.json desktop/
RUN npm ci -w paperlark-frontend
COPY frontend/ frontend/
RUN npm run build -w paperlark-frontend

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/frontend/dist /srv
