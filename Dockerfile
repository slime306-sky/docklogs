FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM docker:cli

RUN apk add --no-cache python3 git && git config --global --add safe.directory '*'

WORKDIR /app
COPY app.py .
COPY --from=frontend-builder /static ./static

EXPOSE 8000
CMD ["python3", "app.py"]
