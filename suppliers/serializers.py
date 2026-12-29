from django.db import transaction
from rest_framework import serializers

from .models import Supplier, SupplierOrder, SupplierOrderItem


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ["id", "name", "tax_id", "contact_name", "phone", "email", "address", "status", "created_at"]

    def validate_name(self, name):
        qs = Supplier.objects.filter(company=self.context["request"].user.company, name__iexact=name)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Já existe um fornecedor com este nome.")
        return name


class SupplierOrderItemSerializer(serializers.ModelSerializer):
    qty = serializers.IntegerField(min_value=1, max_value=1_000_000)

    class Meta:
        model = SupplierOrderItem
        fields = ["description", "qty"]


class SupplierOrderSerializer(serializers.ModelSerializer):
    items = SupplierOrderItemSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)

    class Meta:
        model = SupplierOrder
        fields = ["id", "supplier", "supplier_name", "notes", "items", "created_at"]

    def validate_supplier(self, supplier):
        if supplier.company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError("Fornecedor inválido.")
        if supplier.status != "active":
            raise serializers.ValidationError("O fornecedor está inativo.")
        return supplier

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("Adicione pelo menos um artigo.")
        return items

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop("items")
        order = SupplierOrder.objects.create(**validated_data)
        SupplierOrderItem.objects.bulk_create([SupplierOrderItem(order=order, **i) for i in items])
        return order
