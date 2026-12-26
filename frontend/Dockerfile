# syntax=docker/dockerfile:1
# AnyBot frontend: multi-stage build producing the static PWA bundle.
# The final "static" stage is a scratch image holding the bundle at /.
# The Nginx entrypoint image (deploy/nginx/Dockerfile) builds the same bundle itself;
# this Dockerfile lets you build/export the bundle standalone:
#   docker build --target static --output type=local,dest=./dist-export ./frontend

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM scratch AS static
COPY --from=build /app/dist /
