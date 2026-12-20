"""
Dados REAIS do dashboard (substituem os MOCK_* que existiam no frontend).

Tudo é calculado a partir das vendas (Sale) da empresa do utilizador.
Os blocos "A receber" e "Marketplace" devolvem 0: ainda não existem
modelos de contas a receber nem de marketplace no backend (ver notas
de entrega). Assim o dashboard não mostra números inventados.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncYear
from django.utils import timezone

from .models import Sale


def _day_start(d: date) -> datetime:
    """00:00 (fuso local) do dia `d`, como datetime aware."""
    return timezone.make_aware(datetime.combine(d, time.min))


def _period_range(period: str, today: date):
    """Devolve (início, fim_exclusivo) do período pedido."""
    if period == "today":
        return today, today + timedelta(days=1)
    if period == "yesterday":
        return today - timedelta(days=1), today
    if period == "week":
        return today - timedelta(days=6), today + timedelta(days=1)
    if period == "year":
        return today - timedelta(days=364), today + timedelta(days=1)
    # "month" (padrão): últimos 30 dias
    return today - timedelta(days=29), today + timedelta(days=1)


def _change_pct(current: Decimal, previous: Decimal) -> float:
    """Variação percentual vs. período anterior (0 se não havia base)."""
    if not previous:
        return 100.0 if current else 0.0
    return round(float((current - previous) / previous * 100), 1)


def _totals(qs, start: date, end: date):
    agg = qs.filter(created_at__gte=_day_start(start), created_at__lt=_day_start(end)).aggregate(
        n=Count("id"), total=Sum("total")
    )
    return agg["n"] or 0, agg["total"] or Decimal("0")


def build_dashboard(company, period: str = "month") -> dict:
    today = timezone.localdate()
    # só vendas PAGAS contam (pendentes/falhadas de Debito Pay ficam de fora)
    sales = Sale.objects.filter(company=company, payment_status="paid")

    # ---- KPIs: período atual vs. período anterior do mesmo tamanho -------
    start, end = _period_range(period, today)
    length = end - start
    count, revenue = _totals(sales, start, end)
    prev_count, prev_revenue = _totals(sales, start - length, start)

    kpis = {
        "total_sales": count,
        "total_sales_change": _change_pct(Decimal(count), Decimal(prev_count)),
        "revenue": float(revenue),
        "revenue_change": _change_pct(revenue, prev_revenue),
        "average_ticket": float(revenue / count) if count else 0,
        # Sem modelos no backend (ainda): 0, nunca valores inventados.
        "receivable": 0,
        "overdue_receivables": 0,
        "marketplace_proposals": 0,
        "new_marketplace_proposals": 0,
    }

    # ---- Gráficos: série diária / semanal / mensal / anual ----------------
    # `date` vai em ISO para o frontend formatar o rótulo no idioma do utilizador.
    daily_start = today - timedelta(days=6)
    by_day = {
        row["d"]: row["v"]
        for row in sales.filter(created_at__gte=_day_start(today - timedelta(days=27)))
        .annotate(d=TruncDate("created_at")).values("d").annotate(v=Sum("total"))
    }
    daily = [
        {"date": (daily_start + timedelta(days=i)).isoformat(),
         "value": float(by_day.get(daily_start + timedelta(days=i), 0))}
        for i in range(7)
    ]

    weekly = []
    for w in range(3, -1, -1):  # 4 semanas, da mais antiga para a atual
        w_end = today - timedelta(days=7 * w)
        w_start = w_end - timedelta(days=6)
        total = sum(v for d, v in by_day.items() if w_start <= d <= w_end)
        weekly.append({"date": w_start.isoformat(), "value": float(total)})

    month_first = today.replace(day=1)
    months = []
    for i in range(11, -1, -1):  # 12 meses
        y, m = month_first.year, month_first.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append(date(y, m, 1))
    by_month = {
        (row["d"].year, row["d"].month): row["v"]
        for row in sales.filter(created_at__gte=_day_start(months[0]))
        .annotate(d=TruncMonth("created_at")).values("d").annotate(v=Sum("total"))
    }
    monthly = [{"date": m.isoformat(), "value": float(by_month.get((m.year, m.month), 0))} for m in months]

    years = [today.year - i for i in range(4, -1, -1)]  # 5 anos
    by_year = {
        row["d"].year: row["v"]
        for row in sales.filter(created_at__gte=_day_start(date(years[0], 1, 1)))
        .annotate(d=TruncYear("created_at")).values("d").annotate(v=Sum("total"))
    }
    yearly = [{"date": date(y, 1, 1).isoformat(), "value": float(by_year.get(y, 0))} for y in years]

    # ---- Últimas transações ------------------------------------------------
    recent = [
        {
            "id": s.id,
            "receipt_number": s.invoice_number or f"#{s.id}",
            "customer": s.customer_phone or "",  # vazio -> o frontend mostra "Consumidor final"
            "total": float(s.total),
            "payment_type": s.payment_type,
            "payment_status": "paid",  # toda venda registada no POS já está paga
            "created_at": s.created_at.isoformat(),
        }
        for s in sales.order_by("-created_at")[:5]
    ]

    return {
        "kpis": kpis,
        "chart": {"daily": daily, "weekly": weekly, "monthly": monthly, "yearly": yearly},
        "recent_transactions": recent,
        "recent_proposals": [],  # sem modelo de marketplace ainda
    }
