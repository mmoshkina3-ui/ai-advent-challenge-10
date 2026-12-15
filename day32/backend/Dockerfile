FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
COPY shared/package.json shared/package.json
COPY backend/package.json backend/package.json
COPY frontend/package.json frontend/package.json
COPY mobile/package.json mobile/package.json
RUN npm ci --workspace=@day32/shared --workspace=@day32/backend --include-workspace-root
COPY tsconfig.base.json ./
COPY shared shared
COPY backend backend
RUN npm run build -w @day32/shared && npm run build -w @day32/backend

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
ENV PORT=8782
COPY package.json package-lock.json ./
COPY shared/package.json shared/package.json
COPY backend/package.json backend/package.json
COPY frontend/package.json frontend/package.json
COPY mobile/package.json mobile/package.json
RUN npm ci --omit=dev --workspace=@day32/shared --workspace=@day32/backend --include-workspace-root
COPY --from=build /app/shared/dist shared/dist
COPY --from=build /app/backend/dist backend/dist
EXPOSE 8782
USER node
CMD ["node", "backend/dist/server.js"]
