FROM docker:cli

RUN apk add --no-cache python3 git && git config --global --add safe.directory '*'

WORKDIR /app
COPY app.py .

EXPOSE 8000
CMD ["python3", "app.py"]
