FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home player && mkdir -p data logs reports
# Riyadh time, so the day's limits start at midnight here and callers know the hour
ENV TZ="<+03>-3"
EXPOSE 8000
CMD ["sh", "serve.sh"]
