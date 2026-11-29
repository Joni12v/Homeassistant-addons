FROM python:3.13-alpine

RUN apk add --no-cache build-base linux-headers \
    && pip install --no-cache-dir \
       pi5neo==1.1.0 \
       paho-mqtt==2.1.0 \
    && apk del build-base linux-headers

WORKDIR /app
COPY main.py /app/main.py

CMD ["python", "-u", "/app/main.py"]
