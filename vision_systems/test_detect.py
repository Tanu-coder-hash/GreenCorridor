import unittest
from detect import Candidate

A = [([0, 0, 50, 50], .60)]
B = [([100, 100, 150, 150], .9)]


class TestCandidate(unittest.TestCase):
    def events(self, *frames):
        track = Candidate()
        return [i for i, frame in enumerate(frames) if track.update(frame)]

    def test_isolated(self):
        self.assertEqual(self.events(A, [], [], [], [], A, A), [])

    def test_three_of_five(self):
        self.assertEqual(self.events(A, [], A, [], A), [4])

    def test_continuous(self):
        self.assertEqual(self.events(*([A] * 12)), [2])

    def test_ambiguous(self):
        self.assertEqual(self.events(A, A, A+B, A), [])

    def test_jump(self):
        self.assertEqual(self.events(A, A, B, B, B), [4])

    def test_threshold(self):
        self.assertEqual(self.events(A, A, [(A[0][0], .599)]), [])

    def test_new_episode(self):
        self.assertEqual(self.events(A, A, A, [], [], [], [], [], A, A, A), [2, 10])


if __name__ == "__main__":
    unittest.main()
