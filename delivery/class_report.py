from delivery.lookup import describe_delivery
from delivery.receipt_store import list_deliveries_by_class
from orders.papers import get_class
from workshop import missing


def build_class_report(db, class_id):
    session = get_class(db, class_id)
    if session is None:
        raise missing('class is unknown')
    deliveries = [describe_delivery(db, receipt) for receipt in list_deliveries_by_class(db, class_id)]
    return {'class': session.to_json(), 'count': len(deliveries), 'deliveries': deliveries}
