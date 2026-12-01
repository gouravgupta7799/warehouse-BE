from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Admin"
    AUDITOR = "auditor", "Auditor"
    TECHNICIAN = "technician", "Technician"


# Roles an admin may assign through the API. Admin accounts are created only by
# the seed command or `createsuperuser` (the brief asks admins to assign
# auditor/technician roles).
ASSIGNABLE_ROLES = (Role.AUDITOR, Role.TECHNICIAN)


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.AUDITOR)
    # Demo accounts are managed by `seed_demo`; the API refuses to change them so
    # a reviewer cannot lock the shared hosted demo out.
    is_demo = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def is_admin_role(self) -> bool:
        return self.role == Role.ADMIN

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
