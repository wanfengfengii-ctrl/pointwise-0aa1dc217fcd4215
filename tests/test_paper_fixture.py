import unittest

from paper_fixture import Face, FixtureConflict, PaperTable, Reading


def paper(layer, mark='white', cover=None):
    return PaperTable(base_color='white', top_color='blue', artwork_layer=layer,
                      mark=mark, cover_color=cover)


class PaperFixtureTests(unittest.TestCase):
    def test_same_mark_separate_effects(self):
        bottom = paper('base')
        top = paper('top', cover='white')
        self.assertEqual(bottom.view(), Face('blue', False))
        self.assertEqual(bottom.view(), top.view())
        self.assertEqual(bottom.apply('probe'), Reading('probe', Face('blue', False), 'white'))
        self.assertEqual(top.apply('probe'), Reading('probe', Face('blue', False), 'white'))
        self.assertEqual(bottom.apply('peel'), Reading('peel', Face('white', False)))
        self.assertEqual(top.apply('cover'), Reading('cover', Face('white', True)))
        self.assertTrue(bottom.artwork_intact_for_test())
        self.assertTrue(top.artwork_intact_for_test())

        wrong = paper('top', cover='white')
        self.assertEqual(wrong.apply('peel').face, Face('white', False))
        self.assertFalse(wrong.artwork_intact_for_test())
        wrong.apply('cover')
        self.assertFalse(wrong.artwork_intact_for_test())

    def test_unsuitable_cover_seals_corner_and_existing_layers(self):
        sealed = paper('base')
        self.assertEqual(sealed.apply('cover'), Reading('cover', Face('blue', True)))
        for action in ('probe', 'peel', 'cover'):
            with self.subTest(action=action), self.assertRaises(FixtureConflict):
                sealed.apply(action)
        self.assertEqual(sealed.view(), Face('blue', True))
        self.assertTrue(sealed.artwork_intact_for_test())

    def test_split_marks_and_direct_cover(self):
        for layer, mark, action, edge in (('base', 'white', 'peel', False), ('top', 'black', 'cover', True)):
            with self.subTest(layer=layer):
                tested = paper(layer, mark, cover='white')
                self.assertEqual(tested.apply('probe').corner_mark, mark)
                with self.assertRaises(FixtureConflict):
                    tested.apply('probe')
                self.assertEqual(tested.apply(action), Reading(action, Face('white', edge)))
                self.assertTrue(tested.artwork_intact_for_test())
                direct = paper(layer, mark, cover='white')
                self.assertEqual(direct.apply('cover'), Reading('cover', Face('white', True)))
                self.assertTrue(direct.artwork_intact_for_test())
                with self.assertRaises(FixtureConflict):
                    direct.apply('probe')
