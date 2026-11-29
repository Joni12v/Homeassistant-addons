FROM python:3.13-alpine
RUN apk add --no-cache tzdata && pip install --no-cache-dir luma.oled==3.14.0 paho-mqtt==2.1.0 Flask==3.1.2 waitress==3.0.2 gpiod==2.4.0
WORKDIR /app
COPY main.py dashboard.py infrared.py index.html README.md /app/
CMD ["python", "-u", "/app/main.py"]
