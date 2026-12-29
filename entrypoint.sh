#!/bin/sh
set -e

echo "Aguardando o banco de dados..."
python manage.py wait_for_db

echo "Aplicando migrações..."
python manage.py migrate --noinput

echo "Coletando arquivos estáticos..."
python manage.py collectstatic --noinput

echo "Criando/corrigindo superusuário..."
python manage.py create_superuser

exec "$@"