"""
Regras de criação de vendas, partilhadas entre:
  • a venda normal do POS (dinheiro/cartão-maquininha) — nasce PAGA;
  • a venda paga por Debito Pay (M-Pesa, e-Mola, mKesh, cartão online) —
    nasce PENDENTE, com o stock já reservado.

Toda a lógica de preços/impostos/stock fica aqui, num só lugar.
"""
from decimal import Decimal

from django.db import transaction
from rest_framework import serializers

from inventory.models import Product

from .models import Sale, SaleItem


@transaction.atomic
def create_sale(user, items_data, payment_type="cash", customer_phone="", payment_status="paid",
                reseller=False) -> Sale:
    """Cria a venda inteira numa transação: valida stock, calcula totais com os
    preços DO SERVIDOR (nunca do cliente) e debita o stock."""
    company = user.company
    product_ids = [i["product_id"] for i in items_data]
    # select_for_update trava as linhas: duas vendas simultâneas não vendem o mesmo stock
    products = {p.id: p for p in Product.objects.select_for_update().filter(company=company, id__in=product_ids)}
    missing = set(product_ids) - set(products.keys())
    if missing:
        raise serializers.ValidationError({"items": f"Produto(s) inválido(s) para esta empresa: {missing}"})

    subtotal = Decimal("0")
    tax_total = Decimal("0")
    line_items = []
    for item in items_data:
        product = products[item["product_id"]]
        qty = item["qty"]
        if product.qty < qty:
            raise serializers.ValidationError(
                {"items": f"Estoque insuficiente para '{product.name}' (disponível: {product.qty})"}
            )
        price = product.sales_price
        if reseller and product.reseller_price is not None:
            price = product.reseller_price
        line_subtotal = price * qty
        line_tax = (line_subtotal * product.tax_category.percentage / Decimal("100")).quantize(Decimal("0.01"))
        subtotal += line_subtotal
        tax_total += line_tax
        line_items.append((product, qty, price, line_tax))

    sale = Sale.objects.create(
        company=company, user=user, customer_phone=customer_phone or "",
        payment_type=payment_type, payment_status=payment_status, is_reseller=reseller,
        subtotal=subtotal, tax_total=tax_total, total=subtotal + tax_total,
    )
    for product, qty, price, line_tax in line_items:
        SaleItem.objects.create(
            sale=sale, product=product, barcode=product.barcode, name=product.name,
            qty=qty, unit_price=price, tax_amount=line_tax,
            line_total=(price * qty) + line_tax,
        )
        product.qty -= qty
        product.save(update_fields=["qty"])

    sale.invoice_number = f"FT-{company.id:03d}-{sale.id:06d}"
    sale.save(update_fields=["invoice_number"])
    return sale


@transaction.atomic
def restore_stock(sale: Sale) -> None:
    """Devolve ao stock os itens de uma venda cujo pagamento falhou/expirou."""
    items = list(sale.items.select_related("product"))
    products = {p.id: p for p in Product.objects.select_for_update().filter(id__in=[i.product_id for i in items])}
    for item in items:
        product = products[item.product_id]
        product.qty += item.qty
        product.save(update_fields=["qty"])


@transaction.atomic
def redebit_stock(sale: Sale) -> bool:
    """Caso raro: o pagamento chegou DEPOIS de a venda ter sido cancelada (stock
    devolvido). Tenta debitar de novo. Devolve False se já não há stock."""
    items = list(sale.items.select_related("product"))
    products = {p.id: p for p in Product.objects.select_for_update().filter(id__in=[i.product_id for i in items])}
    if any(products[i.product_id].qty < i.qty for i in items):
        return False
    for item in items:
        product = products[item.product_id]
        product.qty -= item.qty
        product.save(update_fields=["qty"])
    return True


def send_sale_confirmation_sms(sale: Sale) -> None:
    """SMS de confirmação de compra (só se o cliente informou telefone)."""
    if not sale.customer_phone:
        return
    from notifications.tasks import send_sms

    send_sms(
        sale.customer_phone,
        f"Compra confirmada! Total: {sale.total} MT. Fatura {sale.invoice_number}. Obrigado pela preferência!",
        event="sale_completed",
        company=sale.company,
    )
