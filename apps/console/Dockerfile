FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home console && mkdir /data && chown console:console /data
COPY console.py oidc_provider.py input_guard.py .
COPY static ./static
USER console
ENV CONSOLE_DATA_DIR=/data
EXPOSE 8090
CMD ["uvicorn","console:app_factory","--factory","--host","0.0.0.0","--port","8090","--no-access-log","--workers","1"]
