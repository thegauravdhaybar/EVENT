Redis: on Windows, run it in Docker: docker run -p 6379:6379 redis. Then set REDIS_URL=redis://localhost:6379/0 in .env.
Django: python manage.py runserver
Celery worker, which runs the jobs: celery -A <project> worker -l info --pool=solo. Windows needs --pool=solo.
Celery beat, which triggers the scheduled jobs: celery -A <project> beat -l info


TERMINAL 1: python manage.py runserver 0.0.0.0:10000
TERMINAL 2: celery -A config worker -l info --pool=solo
TERMINAL 3: celery -A config beat -l info


Logins (password for all: Demo@12345)
  admin       admin@demo.com
  supplier    supplier1@demo.com    Shree Photo Studio
  supplier    supplier2@demo.com    Sur Sangam Band
  supplier    supplier3@demo.com    Annapurna Caterers
  supplier    supplier4@demo.com    Rangoli Decorators
  supplier    supplier5@demo.com    Glow Makeup Artistry
  customer    customer1@demo.com    Priya Shah
  customer    customer2@demo.com    Rohan Mehta
  customer    customer3@demo.com    Sneha Kulkarni
  customer    customer4@demo.com    Vikram Singh
  customer    customer5@demo.com    Anjali Rao