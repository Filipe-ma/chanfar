"""Exportar e importar o inventário em Excel."""
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.db import transaction
from openpyxl import Workbook, load_workbook
from rest_framework.exceptions import ValidationError

from .models import Category, Product, TaxCategory

COLUMNS = ["Código", "Nome", "Categoria", "Imposto", "Preço venda", "Preço revendedor",
           "Preço custo", "Quantidade", "Descrição"]
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000


def export_products(products) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Inventário"
    sheet.append(COLUMNS)
    for p in products.select_related("category", "tax_category"):
        sheet.append([p.barcode, p.name, p.category.name, p.tax_category.name, p.sales_price,
                      p.reseller_price, p.cost_price, p.qty, p.description])
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # texto nunca é interpretado como fórmula
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def _money(value, label, required=False):
    if value in (None, ""):
        if required:
            raise ValueError(f"{label} em falta")
        return None
    try:
        number = Decimal(str(value).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError(f"{label} inválido")
    if not number.is_finite() or not 0 <= number < Decimal("100000000"):
        raise ValueError(f"{label} fora dos limites")
    return number


def _text(value, label, limit, required=True):
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise ValueError(f"{label} em falta")
    if len(text) > limit:
        raise ValueError(f"{label} com mais de {limit} caracteres")
    return text


def _parse(row):
    code, name, category, tax, price, reseller, cost, qty, description = row
    if isinstance(code, float) and code.is_integer():
        code = int(code)
    try:
        quantity = Decimal(str(qty if qty not in (None, "") else 0))
        if quantity != quantity.to_integral_value() or not 0 <= quantity <= 1_000_000_000:
            raise ValueError
    except (InvalidOperation, ValueError):
        raise ValueError("Quantidade inválida")
    return {
        "barcode": _text(code, "Código", 32),
        "name": _text(name, "Nome", 125),
        "category": _text(category, "Categoria", 64),
        "tax": _text(tax, "Imposto", 32, required=False) or "Isento",
        "sales_price": _money(price, "Preço venda", required=True),
        "reseller_price": _money(reseller, "Preço revendedor"),
        "cost_price": _money(cost, "Preço custo") or Decimal("0"),
        "qty": int(quantity),
        "description": _text(description, "Descrição", 2000, required=False),
    }


def import_products(upload, company) -> dict:
    """Cria ou actualiza por código de barras. Com um erro, nada é gravado."""
    if upload is None or upload.size > MAX_BYTES:
        raise ValidationError({"detail": "Envie um ficheiro Excel (.xlsx) até 2 MB."})
    try:
        sheet = load_workbook(BytesIO(upload.read()), read_only=True, data_only=True).active
        rows = []
        for row in sheet.iter_rows(values_only=True):
            rows.append(tuple(row))
            if len(rows) > MAX_ROWS + 1:
                break
    except Exception:  # o openpyxl lança vários tipos para ficheiros estragados
        raise ValidationError({"detail": "Não foi possível ler o ficheiro Excel."})

    if not rows or [str(c or "").strip() for c in rows[0][:len(COLUMNS)]] != COLUMNS:
        raise ValidationError({"detail": "Cabeçalho inválido. Use o ficheiro exportado como modelo."})
    if len(rows) > MAX_ROWS + 1:
        raise ValidationError({"detail": f"Máximo de {MAX_ROWS} linhas."})

    parsed, errors = [], []
    for number, row in enumerate(rows[1:], start=2):
        if not any(v not in (None, "") for v in row):
            continue
        try:
            parsed.append(_parse((row + (None,) * len(COLUMNS))[:len(COLUMNS)]))
        except ValueError as exc:
            errors.append(f"Linha {number}: {exc}")
    if errors:
        raise ValidationError({"detail": "; ".join(errors[:10])})

    created = updated = 0
    with transaction.atomic():
        for data in parsed:
            category, _ = Category.objects.get_or_create(company=company, name=data.pop("category"))
            tax, _ = TaxCategory.objects.get_or_create(company=company, name=data.pop("tax"))
            _, is_new = Product.objects.update_or_create(
                company=company, barcode=data.pop("barcode"),
                defaults={**data, "category": category, "tax_category": tax})
            created += is_new
            updated += not is_new
    return {"created": created, "updated": updated}
