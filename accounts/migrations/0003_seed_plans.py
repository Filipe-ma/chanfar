from django.db import migrations

BASE = ["dashboard", "pos", "products", "transactions", "customers", "cash_register", "settings"]
BUSINESS = BASE + ["purchase_orders", "suppliers", "warehouses", "inventory_count", "returns", "promotions",
                   "accounts_receivable", "accounts_payable", "quotations", "online_orders"]
PRO = BUSINESS + ["retail_display", "marketplace", "billing_sms", "employees", "roles", "reports"]


def seed(apps, schema_editor):
    Plan = apps.get_model("accounts", "Plan")
    for order, (slug, name, price, menus) in enumerate(
        [("starter", "Starter", 1500, BASE), ("business", "Business", 3500, BUSINESS), ("pro", "Pro", 7500, PRO)], 1
    ):
        # get_or_create: nunca altera planos que já existam.
        Plan.objects.get_or_create(slug=slug, defaults={"name": name, "price": price, "menus": menus, "order": order})


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_plan_alter_role_options_alter_user_options_and_more")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
