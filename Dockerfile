# ---- 1) build the (unchanged) React UI -------------------------------------------------
FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
# NB: frontend/cronium-prototype.html must be part of this copy -- Tailwind scans it, and
# leaving it out changes the generated CSS (see README "Why is cronium-prototype.html in frontend/?").
COPY frontend/ ./
RUN npm run build

# ---- 2) Python runtime ------------------------------------------------------------------
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY run.py ./
COPY --from=ui /ui/dist ./frontend/dist
COPY frontend/cronium-prototype.html ./frontend/cronium-prototype.html
EXPOSE 3000
CMD ["python", "run.py"]
