FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN useradd --create-home --uid 1000 app

# PDF receipts (billing/receipt_pdf.py): Pango for WeasyPrint, and Noto fonts so Tamil, Telugu, Kannada,
# Malayalam and Hindi letters join correctly. Only the fonts the receipts use are kept (about 4 MB).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-noto-core \
    && find /usr/share/fonts/truetype/noto -type f \
         ! -name 'NotoSans-*' ! -name 'NotoSansTamil-*' ! -name 'NotoSansTelugu-*' ! -name 'NotoSansKannada-*' \
         ! -name 'NotoSansMalayalam-*' ! -name 'NotoSansDevanagari-*' -delete \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN DJANGO_DEBUG=true python manage.py collectstatic --noinput

USER app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "-c", "gunicorn.conf.py"]
