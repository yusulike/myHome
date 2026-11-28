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

COPY myhome.py nest_cast.py shield_atv_remote.py pc_control.py config.json ./
COPY web ./web

EXPOSE 8765

CMD ["python", "myhome.py", "web", "--bind", "0.0.0.0", "--web-port", "8765"]
