from tests.test_runtime import (
    WorkflowCase, face, inspection_body, issue, ok, pickup_body, press_body, release_body,
    request, sample,
)
from workshop import database


class DeliveryTests(WorkflowCase):
    def test_v6_observation_cannot_fill(self):
        draft = sample('editions.json')[0]
        for layer in draft['layers']:
            layer.pop()
        expected = [face(0, 'red'), face(1, None)]
        with self.orders() as orders, self.bench() as bench, self.delivery() as delivery:
            self.assertEqual(ok(orders, 'POST', '/editions', draft)['surface'], expected)
            ok(bench, 'POST', '/bench/pickups', pickup_body(issue(orders, 'P')))
            partial = press_body('P', layers=(('red', None),))
            receipt = ok(bench, 'POST', '/bench/impressions', partial)
            missing = inspection_body('P', receipt, observations=expected, inspection_id='I-MISSING')
            result = ok(delivery, 'POST', '/inspections', missing)
            self.assertEqual(result['status'], 'missing_evidence')
            self.assertEqual(result['coverage']['missing_press'], [[1, 0]])
            self.assertEqual(result['coverage']['missing_observation'], [])
            self.assertEqual(ok(delivery, 'GET', '/inspections/I-MISSING'), result)
            self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('P', 'I-MISSING'))[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)
            full = press_body('P', layers=(('red', None), ()), operation_id='J-FULL')
            receipt = ok(bench, 'POST', '/bench/impressions', full)
            self.assertEqual(receipt['surface'], expected)
            no_view = inspection_body('P', receipt, observations=expected[:1], inspection_id='I-NO-VIEW')
            result = ok(delivery, 'POST', '/inspections', no_view)
            self.assertEqual(result['status'], 'missing_evidence')
            self.assertEqual(result['coverage']['missing_observation'], [[1, 0]])
            result = ok(delivery, 'POST', '/inspections', inspection_body('P', receipt, observations=expected))
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(ok(delivery, 'POST', '/deliveries', release_body('P'))['paper_id'], 'P')

    def test_v7_other_paper_or_edition_evidence(self):
        with self.orders() as orders, self.bench() as bench, self.delivery() as delivery:
            self.freeze(orders)
            self.freeze(orders, 1)
            p = self.make_press(orders, bench, 'P')
            q = self.make_press(orders, bench, 'Q')
            self.assertEqual(p['surface'], q['surface'])
            for bad in (q, {**p, 'edition_id': 'E2'}):
                self.assertEqual(request(delivery, 'POST', '/inspections', inspection_body('P', bad))[0], 409)
            self.assertEqual(request(delivery, 'GET', '/inspections/I-P')[0], 404)
            with database(self.counter_db) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM press_evidence').fetchone()[0], 0)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)
            self.assertEqual(request(delivery, 'GET', '/deliveries/Q')[0], 404)
            result = ok(delivery, 'POST', '/inspections', inspection_body('P', p))
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('Q', 'I-P'))[0], 409)
            self.assertEqual(ok(delivery, 'POST', '/deliveries', release_body('P'))['paper_id'], 'P')

    def test_v8_surface_mismatch(self):
        with self.orders() as orders, self.bench() as bench, self.delivery() as delivery:
            self.freeze(orders)
            receipt = self.make_press(orders, bench, 'P')
            wrong = press_body('P', layers=(('white',), ('blue',)), operation_id='J-COLOR')
            wrong_receipt = ok(bench, 'POST', '/bench/impressions', wrong)
            cases = (
                ('press', wrong_receipt, [face(0, 'red'), face(1, 'blue')]),
                ('observation', receipt, [face(0, 'white'), face(1, 'blue')]),
            )
            for source, actual, observed in cases:
                with self.subTest(source=source):
                    check_id = f'I-{source}'
                    body = inspection_body('P', actual, observations=observed, inspection_id=check_id)
                    result = ok(delivery, 'POST', '/inspections', body)
                    self.assertEqual(result['status'], 'mismatch')
                    self.assertEqual(result['differences'][source], [
                        {'cell': [0, 0], 'expected': 'red', 'actual': 'white'},
                    ])
                    self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('P', check_id))[0], 409)
            extra = [face(0, 'red'), face(1, 'blue'), face(2, 'red')]
            result = ok(delivery, 'POST', '/inspections', inspection_body('P', receipt, observations=extra))
            self.assertEqual(result['status'], 'mismatch')
            self.assertEqual(result['coverage']['extra_observation'], [[2, 0]])
            self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('P'))[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)

    def test_v8_release_replay_and_frozen_trace(self):
        with self.orders() as orders, self.bench() as bench:
            old = self.freeze(orders)
            press = self.make_press(orders, bench, 'P')
        with self.delivery() as delivery:
            ok(delivery, 'POST', '/inspections', inspection_body('P', press))
            self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('P'), discard=True), (200, None))
        with database(self.counter_db) as db:
            saved_no = db.execute('SELECT delivery_no FROM deliveries WHERE paper_id = ?', ('P',)).fetchone()[0]
        with self.orders() as orders:
            self.freeze(orders, 1)
        with self.delivery() as delivery:
            first = ok(delivery, 'POST', '/deliveries', release_body('P'))
            self.assertEqual(first['delivery_id'], f'D-{saved_no}')
            self.assertEqual(first['inspection_id'], 'I-P')
            second_inspection = inspection_body('P', press, inspection_id='I-SECOND')
            ok(delivery, 'POST', '/inspections', second_inspection)
            self.assertEqual(ok(delivery, 'POST', '/deliveries', release_body('P', 'I-SECOND')), first)
            self.assertEqual(request(delivery, 'POST', '/deliveries', release_body('P', 'I-ABSENT'))[0], 409)
            expected = {'receipt': first, 'edition': old}
            self.assertEqual(ok(delivery, 'GET', '/deliveries/P'), expected)
            report = ok(delivery, 'GET', '/classes/C/deliveries')
            self.assertEqual(report['count'], 1)
            self.assertEqual(report['deliveries'], [expected])
        with database(self.counter_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM deliveries').fetchone()[0], 1)

    def test_v8_class_scope(self):
        with self.orders() as orders, self.bench() as bench, self.delivery() as delivery:
            self.freeze(orders)
            issue(orders, 'Q')
            self.assertEqual(ok(delivery, 'GET', '/classes/C/deliveries')['deliveries'], [])
            delivered = {}
            for paper in ('P', 'R'):
                press = self.make_press(orders, bench, paper)
                ok(delivery, 'POST', '/inspections', inspection_body(paper, press))
                delivered[paper] = ok(delivery, 'POST', '/deliveries', release_body(paper))
            for class_id, paper in (('C', 'P'), ('C2', 'R')):
                report = ok(delivery, 'GET', f'/classes/{class_id}/deliveries')
                self.assertEqual(report['count'], 1)
                self.assertEqual(report['deliveries'][0]['receipt'], delivered[paper])
                self.assertEqual(report['deliveries'][0]['edition']['edition_id'], 'E1')
            self.assertEqual(request(delivery, 'GET', '/deliveries/Q')[0], 404)
            self.assertEqual(request(delivery, 'GET', '/classes/UNKNOWN/deliveries')[0], 404)
