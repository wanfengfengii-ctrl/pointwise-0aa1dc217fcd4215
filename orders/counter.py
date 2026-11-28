from pathlib import Path

from orders.issue import get_order, init_orders, issue_order
from orders.papers import init_papers, register_class, register_paper
from orders.reconcile import get_pickup_ack, init_pickup_acks, record_pickup_ack
from proof.artwork import init_artworks
from proof.editions import freeze_edition, get_edition, init_editions
from repair.permits import get_repair_record, init_repair_permits, issue_repair
from workshop import (
    Problem, array, atomic, database, dumps, identifier, json_server, loads,
    missing, object_fields, run_server, service_parser,
)


def init_order_schema(db):
    init_artworks(db)
    init_editions(db)
    init_papers(db)
    init_orders(db)
    init_pickup_acks(db)
    init_repair_permits(db)


def initialize_order_counter(db_path):
    with database(db_path) as db, atomic(db):
        init_order_schema(db)


def import_sample(db_path, raw):
    object_fields(raw, 'classes', 'papers')
    classes = array(raw['classes'], 'classes')
    papers = array(raw['papers'], 'papers')
    initialize_order_counter(db_path)
    with database(db_path) as db, atomic(db):
        return {
            'classes': [register_class(db, entry).to_json() for entry in classes],
            'papers': [register_paper(db, entry).to_json() for entry in papers],
        }


def dispatch_order_request(db, method, path, raw=None):
    if method == 'POST':
        if path == '/classes':
            return register_class(db, raw).to_json()
        if path == '/papers':
            return register_paper(db, raw).to_json()
        if path == '/editions':
            return freeze_edition(db, raw).to_json()
        if path == '/orders':
            return issue_order(db, raw).to_json()
        if path == '/repair-orders':
            return issue_repair(db, raw)
    parts = path.split('/')
    match method, parts:
        case 'GET', ['', 'editions', edition_id]:
            edition = get_edition(db, identifier(edition_id, 'edition_id'))
            if edition is None:
                raise missing('edition is unknown')
            return edition.to_json()
        case 'GET', ['', 'orders', order_id]:
            order = get_order(db, identifier(order_id, 'order_id'))
            if order is None:
                raise missing('order is unknown')
            ack = get_pickup_ack(db, order_id)
            return {
                'packet': order.to_json(),
                'status': 'picked_up' if ack else 'issued',
                'pickup_ack': ack.to_json() if ack else None,
            }
        case 'POST', ['', 'orders', order_id, 'pickup-ack']:
            return record_pickup_ack(db, identifier(order_id, 'order_id'), raw).to_json()
        case 'GET', ['', 'repair-orders', repair_id]:
            record = get_repair_record(db, identifier(repair_id, 'repair_id'))
            if record is None:
                raise missing('repair order is unknown')
            return record.response()
        case _:
            raise missing('unknown order counter route')


def serve_order_counter(db_path, port=0):
    initialize_order_counter(db_path)
    return json_server(db_path, dispatch_order_request, port)


def main():
    parser, commands = service_parser('Edition and paper order counter')
    sample = commands.add_parser('import-sample')
    sample.add_argument('file', type=Path)
    args = parser.parse_args()
    if args.command == 'serve':
        run_server(serve_order_counter(args.db, args.port))
    elif args.command == 'init':
        initialize_order_counter(args.db)
    else:
        try:
            result = import_sample(args.db, loads(args.file.read_text(encoding='utf-8')))
        except (OSError, ValueError, Problem) as error:
            parser.exit(1, f'{error}\n')
        print(dumps(result))


if __name__ == '__main__':
    main()
