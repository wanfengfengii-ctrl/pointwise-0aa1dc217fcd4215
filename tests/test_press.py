from tests.test_runtime import WorkflowCase, face, issue, ok, pickup_body, press_body, request
from workshop import database


class PressTests(WorkflowCase):
    def test_v4_wrong_paper_can_retry_with_actual_paper(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            original = issue(orders, 'P')
            issue(orders, 'Q')
            wrong = pickup_body(original, 'Q')
            self.assertEqual(request(bench, 'POST', '/bench/pickups', wrong)[0], 409)
            self.assertEqual(request(bench, 'POST', '/bench/impressions', press_body('P'))[0], 409)
            self.assertEqual(ok(orders, 'GET', '/orders/O-P')['status'], 'issued')
            ack = ok(bench, 'POST', '/bench/pickups', pickup_body(original))
            self.assertEqual((ack['paper_id'], ack['order_id'], ack['edition_id']), ('P', 'O-P', 'E1'))

    def test_v4_ack_replay(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            original = issue(orders, 'P')
            pickup = pickup_body(original)
            ack = ok(bench, 'POST', '/bench/pickups', pickup)
            self.assertEqual(ok(bench, 'POST', '/bench/pickups', pickup), ack)
            url = '/orders/O-P/pickup-ack'
            for changed in ({**ack, 'paper_id': 'Q'}, {**ack, 'edition_id': 'E2'}):
                self.assertEqual(request(orders, 'POST', url, changed)[0], 409)
            self.assertEqual(ok(orders, 'GET', '/orders/O-P')['status'], 'issued')
            self.assertEqual(ok(orders, 'POST', url, ack), ack)
            self.assertEqual(ok(orders, 'POST', url, ack), ack)
            self.assertEqual(ok(orders, 'GET', '/orders/O-P'), {
                'packet': original, 'status': 'picked_up', 'pickup_ack': ack,
            })
            self.assertEqual(issue(orders, 'P'), original)

    def test_v5_offline_lost_response_reuses_first_fact(self):
        payload = press_body('P')
        with self.bench() as bench:
            with self.orders() as orders:
                self.freeze(orders)
                ok(bench, 'POST', '/bench/pickups', pickup_body(issue(orders, 'P')))
            with self.assertRaises(OSError):
                request(orders, 'GET', '/orders/O-P')
            self.assertEqual(request(bench, 'POST', '/bench/impressions', payload, discard=True), (200, None))
        with self.bench() as bench:
            first = ok(bench, 'GET', '/bench/impressions/J-P')
            permuted = {**payload, 'cells': list(reversed(payload['cells']))}
            self.assertEqual(ok(bench, 'POST', '/bench/impressions', permuted), first)
            self.assertEqual(first['receipt_id'], 'press-J-P')
            self.assertEqual(first['surface'], [face(0, 'red'), face(1, 'blue')])
        with database(self.bench_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM press_facts').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM press_receipts').fetchone()[0], 1)

    def test_v5_no_pickup(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            issue(orders, 'P')
            self.assertEqual(request(bench, 'POST', '/bench/impressions', press_body('P'))[0], 409)
            self.assertEqual(request(bench, 'GET', '/bench/impressions/J-P')[0], 404)
        with database(self.bench_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM press_facts').fetchone()[0], 0)

    def test_v5_payload_conflict(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            for paper in ('P', 'Q'):
                ok(bench, 'POST', '/bench/pickups', pickup_body(issue(orders, paper)))
            payload = press_body('P')
            first = ok(bench, 'POST', '/bench/impressions', payload)
            changed = press_body('P', layers=(('white',), ('white', 'blue')))
            same_face = press_body('P', layers=(('red',), ('red', 'blue')))
            for candidate in (changed, same_face, {**payload, 'order_id': 'O-Q'}):
                self.assertEqual(request(bench, 'POST', '/bench/impressions', candidate)[0], 409)
            self.assertEqual(ok(bench, 'GET', '/bench/impressions/J-P'), first)
        with database(self.bench_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM press_facts').fetchone()[0], 1)
