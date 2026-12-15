from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework import serializers, status, viewsets
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Item, Order, OrderLine, OrderSequence
from .serializers import ItemSerializer


class ItemViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only: GET /api/items/ (list) and GET /api/items/<pk>/ (detail)."""

    serializer_class = ItemSerializer
    queryset = (
        Item.objects.select_related("location", "subsubcategory__subcategory__category")
        .prefetch_related("photos")
        .all()
    )

    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.query_params.get("status")
        item_type = self.request.query_params.get("item_type")
        category = self.request.query_params.get("category")
        q = self.request.query_params.get("q")
        if status:
            qs = qs.filter(status=status)
        if item_type:
            qs = qs.filter(item_type=item_type)
        if category:
            qs = qs.filter(subsubcategory__subcategory__category__name__iexact=category)
        if q:
            qs = qs.filter(model_name__icontains=q)
        return qs


class CanRecordEbaySales(BasePermission):
    """The eBay manager's API user, or staff who could create orders anyway."""

    def has_permission(self, request, view):
        return request.user.has_perm("inventory.add_order")


class EbayLineIn(serializers.Serializer):
    line_item_id = serializers.CharField(max_length=50)
    item_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1)


class EbayOrderIn(serializers.Serializer):
    ebay_order_id = serializers.CharField(max_length=60)
    lines = EbayLineIn(many=True, allow_empty=False)


class EbayOrderView(APIView):
    """POST /api/ebay-orders/: record an eBay sale as an IMS order and take the stock off.

    Safe to send again: lines whose eBay line item ID is already recorded are skipped, so a
    sale never takes stock twice. The sale already happened on eBay, so a line is recorded
    even when IMS has fewer units than sold: stock stops at 0 and the shortfall is returned
    (and noted on the order) for someone to look at.
    """

    permission_classes = [CanRecordEbaySales]

    def post(self, request):
        incoming = EbayOrderIn(data=request.data)
        incoming.is_valid(raise_exception=True)
        ebay_order_id = incoming.validated_data["ebay_order_id"]
        lines = {line["line_item_id"]: line for line in incoming.validated_data["lines"]}

        try:
            with transaction.atomic():
                already = set(
                    OrderLine.objects.filter(ebay_line_item_id__in=lines).values_list(
                        "ebay_line_item_id", flat=True
                    )
                )
                new = [line for line_id, line in lines.items() if line_id not in already]
                answer = {
                    "order_number": None,
                    "recorded": [],
                    "already_recorded": sorted(already),
                    "short": [],
                }
                if not new:
                    return Response(answer, status=status.HTTP_200_OK)

                ids = {line["item_id"] for line in new}
                # Locked in id order, like order_new, so two writers can't deadlock.
                locked = Item.objects.select_for_update().filter(pk__in=ids).order_by("pk")
                items = {i.pk: i for i in locked}
                missing = sorted(ids - items.keys())
                if missing:
                    return Response(
                        {"detail": f"No IMS item with id {', '.join(map(str, missing))}."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                order = Order.objects.create(
                    order_number=OrderSequence.next_order_number(),
                    client_name="eBay",
                    client_email=settings.EBAY_ORDER_EMAIL,
                    job_reference=f"eBay order {ebay_order_id}",
                    notes="Recorded automatically from an eBay sale. No email is sent.",
                    created_by=request.user,
                )
                for line in new:
                    item = items[line["item_id"]]
                    OrderLine.objects.create(
                        order=order,
                        item=item,
                        quantity_shipped=line["quantity"],
                        ebay_line_item_id=line["line_item_id"],
                    )
                    taken = min(line["quantity"], item.quantity)
                    if taken < line["quantity"]:
                        answer["short"].append(
                            {
                                "line_item_id": line["line_item_id"],
                                "item_id": item.pk,
                                "sold": line["quantity"],
                                "in_stock": item.quantity,
                            }
                        )
                    item.quantity -= taken
                    item.save(update_fields=["quantity"])
                    answer["recorded"].append(line["line_item_id"])
                if answer["short"]:
                    order.notes += " Sold more than IMS had in stock: check " + ", ".join(
                        items[s["item_id"]].model_name for s in answer["short"]
                    )
                    order.save(update_fields=["notes"])
                answer["order_number"] = order.order_number
        except IntegrityError:
            # Another request recorded the same eBay line at the same moment.
            return Response(
                {"detail": "Recorded by another request just now. Send again to confirm."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(answer, status=status.HTTP_201_CREATED)
