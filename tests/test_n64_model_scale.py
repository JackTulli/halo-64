"""Models longer than the vertices' 16 bits reach, without retail data."""
import struct
import unittest

from tools.n64.models import MODEL_SCALE, ModelConverter, scale_shift


class ModelScaleTests(unittest.TestCase):
    def test_a_model_in_range_keeps_its_size(self):
        for least, greatest in ((0.0, 0.0), (-1.0, 14.2), (-32.0, 31.9), (0.0, 32767 / MODEL_SCALE)):
            with self.subTest(least=least, greatest=greatest):
                self.assertEqual(scale_shift(least, greatest), 0)

    def test_a_longer_model_fits_at_the_smallest_shift(self):
        for greatest in (32.0, 33.9, 68.8, 341.3, 5000.0):
            shift = scale_shift(0.0, greatest)
            with self.subTest(greatest=greatest):
                self.assertGreater(shift, 0)
                self.assertLessEqual(greatest / (1 << shift) * MODEL_SCALE, 32767)
                self.assertGreater(greatest / (1 << (shift - 1)) * MODEL_SCALE, 32767)

    def test_the_stored_place_comes_back(self):
        place = (1.83, -1.29, -341.3)
        shift = scale_shift(min(place), max(place))
        converter = ModelConverter.__new__(ModelConverter)
        for scale, limit in ((1.0 / (1 << shift), (1 << shift) / MODEL_SCALE), (1.0, None)):
            converter.storage_scale = scale
            vertex = converter.stored((0, place, (0.0, 0.0), 1.0, (0.0, 0.0, 1.0)))
            packed = struct.unpack_from(">3h", converter.pack_pair(vertex, vertex, lambda st: st))
            with self.subTest(scale=scale):
                if limit is None:
                    # (without the scale the long side is cut at 32 units)
                    self.assertEqual(packed[2], -32768)
                    continue
                for c, s in zip(place, packed):
                    self.assertAlmostEqual(s / MODEL_SCALE * (1 << shift), c, delta=limit)


if __name__ == "__main__":
    unittest.main()
