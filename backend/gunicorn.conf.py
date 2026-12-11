# Gunicorn settings for the API container (read with -c gunicorn.conf.py).
# Threads, not just processes: 3 processes x 3 threads serve 9 requests at once instead of 3, so one
# slow screen (e.g. 1,500 customers) no longer makes every other page wait in line.
# Each thread may hold one database connection: 9 + the scheduler stays under the Supabase session
# pooler's pool size (15 on small plans). Raise GUNICORN_THREADS only if the pool size is larger.
import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("GUNICORN_WORKERS", "3"))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "3"))
timeout = 30
graceful_timeout = 20
keepalive = 5
accesslog = "-"
# Last field = seconds the request took, to spot slow ones:  docker compose ... logs web | grep -E ' [1-9][0-9]*\.[0-9]+s$'
access_log_format = '%(t)s "%(r)s" %(s)s %(b)s %(L)ss'
