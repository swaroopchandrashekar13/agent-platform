# syntax=docker/dockerfile:1
# Two targets:
#   dev  - the Vite dev server (used by the development docker-compose.yml)
#   prod - the built dashboard served by an unprivileged nginx (default)

FROM node:25-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

FROM deps AS build
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine AS prod
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
