"""Passa de planos/assinatura para uma licença simples, sem bloquear quem tinha acesso."""
from datetime import timedelta

from django.db import migrations, models
from django.utils import timezone


def convert(apps, schema_editor):
    Company = apps.get_model("accounts", "Company")
    today = timezone.localdate()
    for company in Company.objects.all():
        if company.paid_forever:
            continue  # fica como "pagamento único"
        company.billing_cycle = "monthly"
        if company.account_status in ("active", "payment_reminder"):
            days = company.paid_days or 30
            start = timezone.localtime(company.activated_at).date() if company.activated_at else today
            company.paid_until = start + timedelta(days=days)
        else:
            company.paid_until = today - timedelta(days=365)  # continuava sem acesso
        company.save(update_fields=["billing_cycle", "paid_until"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_add_maintenance_menu")]
    operations = [
        migrations.AddField(
            model_name="company", name="billing_cycle",
            field=models.CharField(choices=[("lifetime", "Pagamento único"), ("monthly", "Mensal"), ("annual", "Anual")],
                                   default="lifetime", max_length=8, verbose_name="Forma de pagamento"),
        ),
        migrations.AddField(
            model_name="company", name="paid_until",
            field=models.DateField(blank=True, help_text="Obrigatório para pagamento mensal ou anual.",
                                   null=True, verbose_name="Pago até"),
        ),
        migrations.RunPython(convert, migrations.RunPython.noop),
    ]
