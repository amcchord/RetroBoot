"""The actual order model must resolve its source/header limit fail-closed."""
import unittest
from test_selective2d_order import track_limit


class Constants(unittest.TestCase):
    def test_literal(self):
        self.assertEqual(track_limit('#define MAX_TRACK 8\n',''),8)

    def test_actual_header_alias(self):
        self.assertEqual(track_limit('#define MAX_TRACK ATI_COLOR_SLOTS\n',
                                    '#define ATI_COLOR_SLOTS 8\n'),8)

    def test_commented_alias(self):
        self.assertEqual(track_limit('#define MAX_TRACK ATI_COLOR_SLOTS // shared\n',
                                    '#define ATI_COLOR_SLOTS 8 /* slots */\n'),8)

    def test_invalid_and_missing(self):
        cases=[('',''),('#define MAX_TRACK 8\n#define MAX_TRACK 16\n',''),
               ('#define MAX_TRACK ATI_COLOR_SLOTS\n',''),
               ('#define MAX_TRACK ATI_COLOR_SLOTS\n','#define ATI_COLOR_SLOTS 8\n#define ATI_COLOR_SLOTS 16\n'),
               ('#define MAX_TRACK (8)\n',''),('#define MAX_TRACK 4+4\n',''),
               ('#define MAX_TRACK 0\n',''),('#define MAX_TRACK 1000000\n',''),
               ('#define MAX_TRACK ATI_COLOR_SLOTS\n','#define ATI_COLOR_SLOTS 4+4\n'),
               ('#define MAX_TRACK ATI_COLOR_SLOTS\n','#define ATI_COLOR_SLOTS MAX_TRACK\n'),
               ('#define MAX_TRACK ATI_COLOR_SLOTS\n','#define ATI_COLOR_SLOTS OTHER\n#define OTHER ATI_COLOR_SLOTS\n')]
        for source,header in cases:
            with self.subTest(source=source,header=header):
                with self.assertRaises(ValueError):track_limit(source,header)


if __name__=='__main__':
    unittest.main()
