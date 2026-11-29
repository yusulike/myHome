FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Seoul

RUN apt-get update && apt-get install -y --no-install-recommends \
    android-tools-adb \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server ./server
COPY config.example.json ./config.example.json
COPY web ./web
RUN mkdir -p /app/data

EXPOSE 8765

CMD ["python", "server/myhome.py", "web", "--bind", "0.0.0.0", "--web-port", "8765"]
