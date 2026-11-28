import argparse
from pathlib import Path

from bench.station import dispatch_bench_request, initialize_bench_station
from delivery.counter import dispatch_delivery_request, initialize_delivery_counter
from orders.counter import dispatch_order_request
from repair.bench import load_repair_fixtures
from workshop import database, json_server, loads, run_server


def serve_workshop(counter_db, bench_db, port, repair_fixtures=None):
    if Path(counter_db).resolve() == Path(bench_db).resolve():
        raise ValueError("the counter and bench need separate databases")
    initialize_delivery_counter(counter_db)
    initialize_bench_station(bench_db)
    fixtures = load_repair_fixtures(repair_fixtures) if repair_fixtures is not None else {}

    def dispatch(db, method, path, raw):
        if method == "GET" and path == "/health":
            return {"status": "ready"}
        area = path.lstrip("/").partition("/")[0]
        if area == "bench":
            with database(bench_db) as local_db:
                return dispatch_bench_request(local_db, method, path, raw, fixtures)
        if method == "POST" and area == "repair-orders":
            return dispatch_order_request(db, method, path, raw)
        if area in ("inspections", "deliveries", "repair-orders") or (
            method == "GET" and area == "classes"
        ):
            return dispatch_delivery_request(db, method, path, raw)
        return dispatch_order_request(db, method, path, raw)

    return json_server(counter_db, dispatch, port)


def main():
    parser = argparse.ArgumentParser(description="Start the workshop API on loopback")
    parser.add_argument("--host", choices=("127.0.0.1",), required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--counter-db", default="counter.sqlite")
    parser.add_argument("--bench-db", default="bench.sqlite")
    parser.add_argument("--repair-fixtures", type=Path, default=None)
    args = parser.parse_args()
    fixtures = loads(args.repair_fixtures.read_text(encoding="utf-8")) if args.repair_fixtures else None
    run_server(serve_workshop(args.counter_db, args.bench_db, args.port, fixtures))


if __name__ == "__main__":
    main()
