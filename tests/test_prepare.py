from copy import deepcopy

from tests.test_runtime import WorkflowCase, face, issue, ok, request, sample


class PrepareTests(WorkflowCase):
    def test_v1_transparent_and_order_target(self):
        with self.orders() as orders:
            first = self.freeze(orders)
            packet = issue(orders, 'P')
        self.assertEqual(first['surface'], [face(0, 'red'), face(1, 'blue')])
        self.assertEqual(first['region'], [[0, 0], [1, 0]])
        self.assertIsNone(first['layers'][1][0]['color'])
        self.assertEqual(packet['target'], first['surface'])
        self.assertEqual(packet['region'], first['region'])
        self.assertEqual(packet['edition_id'], 'E1')

    def test_v1_opaque_order(self):
        bottom = [{'cell': [2, -1], 'color': 'red'}]
        top = [{'cell': [2, -1], 'color': 'blue'}]
        one = {'edition_id': 'A', 'revision_id': 'RA', 'region': [[2, -1]],
               'palette': ['red', 'blue'], 'layers': [bottom, top]}
        two = {**one, 'edition_id': 'B', 'revision_id': 'RB', 'layers': [top, bottom]}
        with self.orders() as orders:
            self.assertEqual(ok(orders, 'POST', '/editions', one)['surface'], top)
            self.assertEqual(ok(orders, 'POST', '/editions', two)['surface'], bottom)

    def test_v1_fixed_revision(self):
        with self.orders() as orders:
            first = self.freeze(orders)
            later = self.freeze(orders, 1)
            packet = issue(orders, 'P')
            self.assertEqual(ok(orders, 'GET', '/editions/E1'), first)
        self.assertEqual(later['surface'], [face(0, 'white'), face(1, 'red')])
        self.assertEqual(packet['target'], [face(0, 'red'), face(1, 'blue')])
        self.assertEqual(packet['edition_id'], 'E1')

    def test_v2_unknown_ink_leaves_old_edition(self):
        broken = deepcopy(sample('editions.json')[1])
        broken['layers'][0][0]['color'] = 'purple'
        with self.orders() as orders:
            first = self.freeze(orders)
            self.assertEqual(request(orders, 'POST', '/editions', broken)[0], 422)
            self.assertEqual(request(orders, 'GET', '/editions/E2')[0], 404)
            self.assertEqual(ok(orders, 'GET', '/editions/E1'), first)
            self.assertEqual(issue(orders, 'P')['target'], [face(0, 'red'), face(1, 'blue')])
            repaired = self.freeze(orders, 1)
            self.assertEqual(repaired['revision_id'], 'R2')

    def test_v2_out_of_bounds(self):
        broken = sample('editions.json')[1]
        broken['layers'][0].append({'cell': [0, 1], 'color': None})
        with self.orders() as orders:
            first = self.freeze(orders)
            self.assertEqual(request(orders, 'POST', '/editions', broken)[0], 422)
            self.assertEqual(request(orders, 'GET', '/editions/E2')[0], 404)
            self.assertEqual(issue(orders, 'P')['target'], first['surface'])
            self.assertEqual(self.freeze(orders, 1)['surface'], [face(0, 'white'), face(1, 'red')])

    def test_v3_same_order_id_other_paper(self):
        with self.orders() as orders:
            self.freeze(orders)
            first = issue(orders, 'P')
            changed = {'order_id': 'O-P', 'paper_id': 'Q', 'edition_id': 'E1'}
            self.assertEqual(request(orders, 'POST', '/orders', changed)[0], 409)
            self.assertEqual(ok(orders, 'GET', '/orders/O-P')['packet'], first)
            self.assertEqual(issue(orders, 'P'), first)
            self.assertEqual(issue(orders, 'Q')['paper_id'], 'Q')

    def test_v3_paper_exclusive(self):
        with self.orders() as orders:
            self.freeze(orders)
            first = issue(orders, 'P')
            changed = {'order_id': 'O-SECOND', 'paper_id': 'P', 'edition_id': 'E1'}
            self.assertEqual(request(orders, 'POST', '/orders', changed)[0], 409)
            self.assertEqual(request(orders, 'GET', '/orders/O-SECOND')[0], 404)
            self.assertEqual(issue(orders, 'P'), first)
