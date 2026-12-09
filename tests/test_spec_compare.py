import unittest

from experiments.spec_compare import POLICIES, decode, propose


class DecodeControlTest(unittest.TestCase):
    def test_prompt_lookup_never_reads_past_visible_suffix(self):
        self.assertEqual(propose([1,2,3,1,2],4), [3,1,2])
        self.assertEqual(propose([1,2,3],4), [])

    def test_block_verification_matches_incremental_greedy_with_eos(self):
        prompt = [2, 3, 9, 2, 3]
        # Deliberately wrong prefix continuations; each verified position is
        # conditioned on the proposed prefix as in a causal forward pass.
        def verify(output, draft):
            prefix = list(output)
            scores = []
            for i in range(len(draft)+1):
                scores.append({2:3,3:4,4:8}[prefix[-1]] if prefix[-1] in (2,3,4) else 8)
                if i < len(draft):
                    prefix.append(draft[i])
            return scores
        for policy in POLICIES:
            out,stats=decode(prompt,policy,2,verify,32,[8])
            self.assertEqual(out,[2,3,4,8])
            self.assertGreater(stats["rounds"],0)
