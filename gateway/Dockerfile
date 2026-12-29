FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY service.py config.json ./
USER 10001
EXPOSE 8070
HEALTHCHECK --interval=3s --timeout=2s --retries=15 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8070/health', timeout=1)"
CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "8070", "--no-access-log"]
