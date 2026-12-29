from django.db import migrations, models


class Migration(migrations.Migration):
    """Departamento passa a Categoria. Renomeia a tabela — os dados mantêm-se."""

    dependencies = [("inventory", "0002_alter_department_options_alter_product_options_and_more")]

    operations = [
        migrations.RenameModel("Department", "Category"),
        migrations.RenameField("product", "department", "category"),
        migrations.AlterField(
            "category", "company",
            models.ForeignKey(on_delete=models.CASCADE, related_name="categories", to="accounts.company"),
        ),
    ]
