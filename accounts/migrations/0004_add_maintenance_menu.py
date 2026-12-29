from django.db import migrations


def add_menu(apps, schema_editor):
    """Junta "maintenance" aos planos que já incluem fornecedores."""
    Plan = apps.get_model("accounts", "Plan")
    for plan in Plan.objects.all():
        if "suppliers" in (plan.menus or []) and "maintenance" not in plan.menus:
            plan.menus = [*plan.menus, "maintenance"]
            plan.save(update_fields=["menus"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_seed_plans")]
    operations = [migrations.RunPython(add_menu, migrations.RunPython.noop)]
