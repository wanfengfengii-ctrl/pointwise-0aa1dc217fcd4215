from delivery.class_report import build_class_report
from delivery.lookup import lookup_delivery
from delivery.receipt_store import init_receipt_store
from delivery.release import release_paper
from inspection.evidence import init_evidence
from inspection.observations import init_observations
from inspection.results import get_inspection, init_results, inspect_paper
from orders.counter import init_order_schema
from repair.delivery_gate import init_repair_delivery, receive_for_paper
from repair.permits import get_repair_record
from workshop import atomic, database, identifier, json_server, missing, run_server, service_parser


def initialize_delivery_counter(db_path):
    with database(db_path) as db, atomic(db):
        init_order_schema(db)
        init_evidence(db)
        init_observations(db)
        init_results(db)
        init_receipt_store(db)
        init_repair_delivery(db)


def dispatch_delivery_request(db, method, path, raw=None):
    if method == 'POST' and path == '/inspections':
        return inspect_paper(db, raw).to_json()
    if method == 'POST' and path == '/deliveries':
        return release_paper(db, raw).to_json()
    parts = path.split('/')
    if method == 'POST' and len(parts) == 4 and parts[:2] == ['', 'deliveries'] and parts[3] == 'repair-receipt':
        return receive_for_paper(db, identifier(parts[2], 'paper_id'), raw)
    match method, parts:
        case 'GET', ['', 'inspections', inspection_id]:
            result = get_inspection(db, identifier(inspection_id, 'inspection_id'))
            if result is None:
                raise missing('inspection is unknown')
            return result.to_json()
        case 'GET', ['', 'deliveries', paper_id]:
            return lookup_delivery(db, identifier(paper_id, 'paper_id'))
        case 'GET', ['', 'repair-orders', repair_id]:
            record = get_repair_record(db, identifier(repair_id, 'repair_id'))
            if record is None:
                raise missing('repair order is unknown')
            return record.response()
        case 'GET', ['', 'classes', class_id, 'deliveries']:
            return build_class_report(db, identifier(class_id, 'class_id'))
        case _:
            raise missing('unknown delivery counter route')


def serve_delivery_counter(db_path, port=0):
    initialize_delivery_counter(db_path)
    return json_server(db_path, dispatch_delivery_request, port)


def main():
    parser, _ = service_parser('Proof inspection and delivery counter')
    args = parser.parse_args()
    if args.command == 'init':
        initialize_delivery_counter(args.db)
    else:
        run_server(serve_delivery_counter(args.db, args.port))


if __name__ == '__main__':
    main()
