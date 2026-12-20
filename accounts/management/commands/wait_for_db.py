"""Comando de management que espera o banco de dados ficar pronto antes
de aplicar migrações - evita erro de 'connection refused' quando o
container do Django sobe mais rápido que o do Postgres."""
import time

from django.core.management.base import BaseCommand
from django.db import connections
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = "Espera o banco de dados aceitar conexões"

    def handle(self, *args, **options):
        self.stdout.write("Verificando conexão com o banco de dados...")
        db_ready = False
        attempts = 0
        while not db_ready and attempts < 30:
            try:
                connections["default"].cursor()
                db_ready = True
            except OperationalError:
                attempts += 1
                self.stdout.write(f"Banco indisponível, tentando de novo ({attempts}/30)...")
                time.sleep(1)
        if not db_ready:
            self.stderr.write("Banco de dados não respondeu a tempo.")
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS("Banco de dados disponível!"))
