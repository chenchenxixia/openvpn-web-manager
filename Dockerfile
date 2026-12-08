FROM python:3.11-alpine

WORKDIR /app

# 零第三方依赖，只拷贝源码
COPY app/app.py /app/app.py
COPY app/static /app/static

ENV OVPN_DATA_DIR=/etc/openvpn \
    OVPN_WEB_PORT=8089

EXPOSE 8089

CMD ["python3", "/app/app.py"]
