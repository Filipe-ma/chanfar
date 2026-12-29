from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Sum
from django.utils import timezone
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasScreenPermission
from inventory.models import Product
from sales.models import Sale, SaleItem
from suppliers.models import Supplier

from . import serializers as s
from .models import CashSession, InventoryCount, InventoryCountItem, Payable, SaleReturn

ZERO = Decimal("0")


def total(queryset, field) -> Decimal:
    return queryset.aggregate(n=Sum(field))["n"] or ZERO


class ScopedViewSet(viewsets.GenericViewSet):
    """Cada empresa só vê os seus registos."""

    permission_classes = [HasScreenPermission]

    def get_queryset(self):
        return self.model.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company, created_by=self.request.user)

    def validated(self, serializer_class):
        serializer = serializer_class(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


# ── Caixa ──────────────────────────────────────────────────────────────
def session_data(session: CashSession) -> dict:
    end = session.closed_at or timezone.now()
    window = {"created_at__gte": session.created_at, "created_at__lte": end}
    sales = Sale.objects.filter(company=session.company, payment_status="paid", **window)
    by_type = {kind: total(sales.filter(payment_type=kind), "total") for kind in ("cash", "card", "mobile_money")}
    refunds = total(SaleReturn.objects.filter(
        company=session.company, status="refunded", refund_method="cash",
        resolved_at__gte=session.created_at, resolved_at__lte=end), "total")
    cash_in = total(session.movements.filter(kind="in"), "amount")
    cash_out = total(session.movements.filter(kind="out"), "amount")
    expected = session.opening_balance + by_type["cash"] + cash_in - cash_out - refunds
    return {
        "id": session.id, "opened_at": session.created_at, "closed_at": session.closed_at,
        "opening_balance": session.opening_balance, "sales": by_type, "cash_in": cash_in,
        "cash_out": cash_out, "cash_refunds": refunds,
        "expected_balance": session.expected_balance if session.closed_at else expected,
        "counted_balance": session.counted_balance if session.closed_at else None,
        "movements": s.MovementSerializer(session.movements.all(), many=True).data,
    }


class CashViewSet(ScopedViewSet):
    model = CashSession
    required_screen = "cash_register"

    def _open_session(self):
        session = self.get_queryset().select_for_update().filter(closed_at__isnull=True).first()
        if session is None:
            raise ValidationError({"detail": "Não há caixa aberto."})
        return session

    def list(self, request):
        current = self.get_queryset().filter(closed_at__isnull=True).first()
        history = self.get_queryset().filter(closed_at__isnull=False)[:30]
        return Response({
            "current": session_data(current) if current else None,
            "history": [{"id": h.id, "opened_at": h.created_at, "closed_at": h.closed_at,
                         "expected_balance": h.expected_balance, "counted_balance": h.counted_balance}
                        for h in history],
        })

    @action(detail=False, methods=["post"])
    def open(self, request):
        amount = self.validated(s.AmountSerializer)["amount"]
        try:
            with transaction.atomic():
                session = CashSession.objects.create(
                    company=request.user.company, created_by=request.user, opening_balance=amount)
        except IntegrityError:
            raise ValidationError({"detail": "Já existe um caixa aberto."})
        return Response(session_data(session), status=201)

    @action(detail=False, methods=["post"])
    @transaction.atomic
    def movement(self, request):
        data = self.validated(s.MovementSerializer)
        session = self._open_session()
        session.movements.create(created_by=request.user, **data)
        return Response(session_data(session), status=201)

    @action(detail=False, methods=["post"])
    @transaction.atomic
    def close(self, request):
        counted = self.validated(s.AmountSerializer)["amount"]
        session = self._open_session()
        session.expected_balance = session_data(session)["expected_balance"]
        session.counted_balance = counted
        session.closed_at, session.closed_by = timezone.now(), request.user
        session.save()
        return Response(session_data(session))


# ── Contas a pagar ─────────────────────────────────────────────────────
class PayableViewSet(ScopedViewSet, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin):
    model = Payable
    serializer_class = s.PayableSerializer
    required_screen = "accounts_payable"

    def get_queryset(self):
        return super().get_queryset().select_related("supplier").order_by("due_date", "id")

    def perform_destroy(self, instance):
        if instance.paid_amount:
            raise ValidationError({"detail": "Não é possível eliminar uma conta com pagamentos."})
        instance.delete()

    @action(detail=False, methods=["get"])
    def suppliers(self, request):
        return Response(list(Supplier.objects.filter(
            company=request.user.company, status="active").values("id", "name")))

    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        amount = self.validated(s.PaymentSerializer)["amount"]
        payable = self.get_object()
        # actualização condicional: dois cliques nunca pagam a mais
        updated = Payable.objects.filter(pk=payable.pk, paid_amount__lte=F("amount") - amount).update(
            paid_amount=F("paid_amount") + amount)
        if not updated:
            raise ValidationError({"amount": "O valor ultrapassa o que falta pagar."})
        payable.refresh_from_db()
        return Response(self.get_serializer(payable).data)


# ── Devoluções ─────────────────────────────────────────────────────────
class ReturnViewSet(ScopedViewSet, mixins.ListModelMixin):
    model = SaleReturn
    serializer_class = s.SaleReturnSerializer
    required_screen = "returns"

    def get_queryset(self):
        return super().get_queryset().select_related("sale").prefetch_related("items__sale_item")

    @transaction.atomic
    def create(self, request):
        # trava a venda para dois pedidos simultâneos não devolverem o mesmo artigo
        Sale.objects.select_for_update().filter(company=request.user.company, pk=_as_id(request.data.get("sale"))).first()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        items = data.pop("items")
        record = SaleReturn.objects.create(company=request.user.company, created_by=request.user, **data)
        for item in items:
            record.items.create(**item)
        return Response(self.get_serializer(record).data, status=201)

    @action(detail=False, methods=["get"])
    def lookup(self, request):
        """Procura a venda pelo número da factura."""
        sale = Sale.objects.filter(company=request.user.company, payment_status="paid",
                                   invoice_number__iexact=request.query_params.get("invoice", "").strip()).first()
        if sale is None:
            raise ValidationError({"detail": "Factura não encontrada."})
        return Response({"sale": sale.id, "items": [
            {"sale_item": i.id, "name": i.name, "available": i.qty - s.returned_qty(i.id)}
            for i in sale.items.all()]})

    @transaction.atomic
    def _resolve(self, status):
        record = self.get_queryset().select_for_update(of=("self",)).get(pk=self.get_object().pk)
        if record.status != "pending":
            raise ValidationError({"detail": "Esta devolução já foi tratada."})
        if status == "refunded" and record.restock:
            for item in record.items.all():
                Product.objects.filter(pk=item.sale_item.product_id).update(qty=F("qty") + item.qty)
        record.status, record.resolved_at = status, timezone.now()
        record.save(update_fields=["status", "resolved_at"])
        return Response(self.get_serializer(record).data)

    @action(detail=True, methods=["post"])
    def refund(self, request, pk=None):
        return self._resolve("refunded")

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._resolve("rejected")


def _as_id(value) -> int:
    return int(value) if str(value).isdigit() else 0


# ── Contagem de inventário ─────────────────────────────────────────────
class CountViewSet(ScopedViewSet, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin):
    model = InventoryCount
    serializer_class = s.CountSerializer
    required_screen = "inventory_count"

    def get_queryset(self):
        return super().get_queryset().prefetch_related("items__product")

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        products = Product.objects.filter(company=self.request.user.company, is_active=True)
        InventoryCountItem.objects.bulk_create([
            InventoryCountItem(count=serializer.instance, product=p, expected=p.qty) for p in products])

    def _open_count(self):
        count = self.get_queryset().select_for_update().get(pk=self.get_object().pk)
        if count.completed_at:
            raise ValidationError({"detail": "Esta contagem já foi concluída."})
        return count

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def save_items(self, request, pk=None):
        count = self._open_count()
        values = request.data.get("counted")
        if not isinstance(values, dict):
            raise ValidationError({"counted": "Formato inválido."})
        for item in count.items.all():
            value = values.get(str(item.id), item.counted)
            if value in (None, ""):
                item.counted = None
            elif str(value).isdigit() and int(value) <= 1_000_000_000:
                item.counted = int(value)
            else:
                raise ValidationError({"counted": "As quantidades têm de ser números inteiros."})
            item.save(update_fields=["counted"])
        return Response(self.get_serializer(self.get_queryset().get(pk=count.pk)).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def complete(self, request, pk=None):
        count = self._open_count()
        for item in count.items.all():
            if item.counted is None:
                continue
            # aplica a DIFERENÇA, para não apagar vendas feitas durante a contagem
            product = Product.objects.select_for_update().get(pk=item.product_id)
            product.qty = max(product.qty + item.counted - item.expected, 0)
            product.save(update_fields=["qty"])
        count.completed_at = timezone.now()
        count.save(update_fields=["completed_at"])
        return Response(self.get_serializer(count).data)


# ── Relatórios ─────────────────────────────────────────────────────────
class ReportView(APIView):
    permission_classes = [HasScreenPermission]
    required_screen = "reports"

    def get(self, request):
        today = timezone.localdate()
        try:
            start = date.fromisoformat(request.query_params.get("from") or today.replace(day=1).isoformat())
            end = date.fromisoformat(request.query_params.get("to") or today.isoformat())
            since = timezone.make_aware(datetime.combine(start, time.min))
            until = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min))
        except (ValueError, OverflowError):
            raise ValidationError({"detail": "Datas inválidas."})
        company = request.user.company
        sales = Sale.objects.filter(company=company, payment_status="paid",
                                    created_at__gte=since, created_at__lt=until)
        returns = SaleReturn.objects.filter(company=company, status="refunded",
                                            resolved_at__gte=since, resolved_at__lt=until)
        products = Product.objects.filter(company=company, is_active=True)
        return Response({
            "from": start, "to": end,
            "sales_total": total(sales, "total"),
            "sales_count": sales.count(),
            "returns_total": total(returns, "total"),
            "stock_cost": sum((p.cost_price * p.qty for p in products), ZERO),
            "stock_sale": sum((p.sales_price * p.qty for p in products), ZERO),
            "by_payment": list(sales.values("payment_type").annotate(total=Sum("total"), count=Count("id")).order_by("-total")),
            "by_cashier": list(sales.values("user__username").annotate(total=Sum("total"), count=Count("id")).order_by("-total")),
            "top_products": list(SaleItem.objects.filter(sale__in=sales).values("name").annotate(
                qty=Sum("qty"), total=Sum("line_total")).order_by("-total")[:10]),
            "low_stock": list(products.filter(qty__lte=5).order_by("qty").values("name", "qty")[:20]),
        })
