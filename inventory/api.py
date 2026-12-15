from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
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
                    taken = min(line["quantity"], item.quantity)
                    OrderLine.objects.create(
                        order=order,
                        item=item,
                        quantity_shipped=line["quantity"],
                        ebay_line_item_id=line["line_item_id"],
                        ebay_quantity_taken=taken,
                    )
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


class EbayCancelIn(serializers.Serializer):
    line_item_ids = serializers.ListField(
        child=serializers.CharField(max_length=50), allow_empty=False, max_length=200
    )


class EbayCancelView(APIView):
    """POST /api/ebay-orders/cancel/: an eBay sale was cancelled, put its stock back.

    Returns what each line actually took (never more), notes it on the order, and marks the
    line so sending again changes nothing. Lines IMS never recorded are listed as unknown.
    """

    permission_classes = [CanRecordEbaySales]

    def post(self, request):
        incoming = EbayCancelIn(data=request.data)
        incoming.is_valid(raise_exception=True)
        wanted = set(incoming.validated_data["line_item_ids"])
        answer = {"returned": [], "already_returned": [], "unknown": []}
        with transaction.atomic():
            lines = list(
                OrderLine.objects.select_for_update()
                .filter(ebay_line_item_id__in=wanted)
                .select_related("order")
            )
            found = {line.ebay_line_item_id for line in lines}
            answer["unknown"] = sorted(wanted - found)
            todo = [line for line in lines if line.ebay_cancelled_at is None]
            answer["already_returned"] = sorted(found - {line.ebay_line_item_id for line in todo})
            ids = {line.item_id for line in todo}
            # Locked in id order, like order_new, so two writers can't deadlock.
            items = {i.pk: i for i in Item.objects.select_for_update().filter(pk__in=ids).order_by("pk")}
            orders = {}  # one copy per order, so two lines' notes don't overwrite each other
            for line in todo:
                item = items[line.item_id]
                back = line.ebay_quantity_taken or 0
                item.quantity += back
                item.save(update_fields=["quantity"])
                line.ebay_cancelled_at = timezone.now()
                line.save(update_fields=["ebay_cancelled_at"])
                order = orders.setdefault(line.order_id, line.order)
                order.notes += f" eBay sale cancelled: {back} x {item.model_name} put back in stock."
                answer["returned"].append(line.ebay_line_item_id)
            for order in orders.values():
                order.save(update_fields=["notes"])
        answer["returned"].sort()
        return Response(answer)
