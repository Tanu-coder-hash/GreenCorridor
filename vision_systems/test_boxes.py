import unittest

import numpy as np
import torch

from detect import ambulance_boxes


class TestBoxes(unittest.TestCase):
    def infer(self, score):
        def network(tensor):
            self.assertEqual(tuple(tensor.shape), (1, 3, 384, 640))
            # Two overlapping predictions, each scoring higher for Van.
            row = [320, 192, 320, 180, .91, score]
            return (torch.tensor([[row, row]]).transpose(1, 2),)
        frame = np.zeros((540, 960, 3), dtype=np.uint8)
        return ambulance_boxes(frame, network, {0: "Van", 1: "Ambulance"}, 1, "cpu")

    def test_secondary_score_and_suppression(self):
        result = self.infer(.71)
        self.assertEqual(len(result), 1)
        box, score, label, top = result[0]
        self.assertEqual(box, [240, 135, 720, 405])
        self.assertEqual(label, "Van")
        self.assertAlmostEqual(score, .71)
        self.assertAlmostEqual(top, .91)

    def test_van_alone_does_not_qualify(self):
        self.assertEqual(self.infer(.1), [])
