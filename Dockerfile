FROM python:3.11-alpine

WORKDIR /app

# 零第三方依赖，只拷贝源码
COPY app/app.py /app/app.py
COPY app/static /app/static

ENV PYTHONUNBUFFERED=1 \
    OVPN_DATA_DIR=/etc/openvpn \
    OVPN_WEB_PORT=8089

EXPOSE 8089

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["python3", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/' % os.environ.get('OVPN_WEB_PORT', '8089'))"]

CMD ["python3", "/app/app.py"]
