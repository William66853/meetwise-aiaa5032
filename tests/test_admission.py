from concurrent.futures import ThreadPoolExecutor
import unittest

from meetwise.admission import InferenceQueue, Ticket, select_ticket


class AdmissionTest(unittest.TestCase):
    def test_oldest_protection_and_ties(self):
        oldest, newer, last = Ticket(0, 800), Ticket(1, 20), Ticket(2, 20)
        waiting = [oldest, newer, last]
        self.assertEqual(select_ticket(waiting, 7, 8), (newer, "短输入优先"))
        self.assertEqual(select_ticket(waiting, 8, 8), (oldest, "久等优先"))

    def test_real_queue_order_and_timeout_cleanup(self):
        for policy, expected in [("fifo", [800, 20]), ("aged_shortest", [20, 800])]:
            gate = InferenceQueue(slots=1, max_age=60, policy=policy)
            order = []
            def work(size):
                with gate.admit(size, timeout=4):
                    order.append(size)
            with ThreadPoolExecutor(2) as pool:
                with gate.admit(1):
                    for n, size in enumerate([800, 20], start=1):
                        pool.submit(work, size)
                        with gate.condition:
                            self.assertTrue(gate.condition.wait_for(lambda: len(gate.waiting) == n, 2))
                    with self.assertRaisesRegex(ValueError, "超时"):
                        with gate.admit(99, timeout=0.01):
                            self.fail("unexpected admission")
            self.assertEqual(order, expected)
            self.assertEqual((gate.active, gate.waiting), (0, []))
