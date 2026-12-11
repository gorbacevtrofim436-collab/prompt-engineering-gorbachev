FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home bookmate && mkdir /data && chown bookmate /data
COPY --chown=bookmate:bookmate app.py ./
COPY --chown=bookmate:bookmate templates ./templates
COPY --chown=bookmate:bookmate static ./static
USER bookmate
ENV BOOKMATE_DB=/data/books.sqlite3
EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--timeout", "150", "app:app"]
