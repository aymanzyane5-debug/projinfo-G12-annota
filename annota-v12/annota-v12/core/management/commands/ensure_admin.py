"""Crée le premier administrateur à partir des variables ADMIN_USERNAME / ADMIN_PASSWORD (/ ADMIN_EMAIL) s'il n'en existe aucun.
Utilisé au premier démarrage Docker ; sans effet si un administrateur existe déjà."""
import os

from django.core.management.base import BaseCommand

from core.models import User


class Command(BaseCommand):
    help = "Crée le premier administrateur depuis l'environnement (idempotent)."

    def handle(self, *args, **opts):
        if User.objects.filter(role=User.ADMIN).exists() or User.objects.filter(is_superuser=True).exists():
            self.stdout.write("Un administrateur existe déjà : rien à faire.")
            return
        username, password = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
        if not username or not password:
            self.stdout.write("Aucun administrateur et ADMIN_USERNAME / ADMIN_PASSWORD non définis : utilisez `createsuperuser`.")
            return
        User.objects.create_superuser(username=username, password=password, email=os.environ.get("ADMIN_EMAIL", ""),
                                      first_name=os.environ.get("ADMIN_FIRST_NAME", "Admin"))
        self.stdout.write(self.style.SUCCESS(f"Administrateur « {username} » créé. Changez son mot de passe après la première connexion."))
