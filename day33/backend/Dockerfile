FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
COPY shared/package.json shared/package.json
COPY backend/package.json backend/package.json
COPY frontend/package.json frontend/package.json
COPY mobile/package.json mobile/package.json
RUN npm ci --workspace=@day33/shared --workspace=@day33/backend --include-workspace-root
COPY tsconfig.base.json ./
COPY shared shared
COPY backend backend
RUN npm run build -w @day33/shared && npm run build -w @day33/backend

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
ENV PORT=8783
COPY package.json package-lock.json ./
COPY shared/package.json shared/package.json
COPY backend/package.json backend/package.json
COPY frontend/package.json frontend/package.json
COPY mobile/package.json mobile/package.json
RUN npm ci --omit=dev --workspace=@day33/shared --workspace=@day33/backend --include-workspace-root
COPY --from=build /app/shared/dist shared/dist
COPY --from=build /app/backend/dist backend/dist
RUN mkdir -p /data && chown node:node /data
ENV MONITORING_DIR=/data
EXPOSE 8783
USER node
CMD ["node", "backend/dist/server.js"]
