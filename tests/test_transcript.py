import unittest

from occ.transcript import claude_transcript_blocks


class ClaudeTranscriptBlocksTests(unittest.TestCase):
    def test_compact_summary_is_skipped_and_other_blocks_keep_order(self):
        entries = [
            {"type": "user", "message": {"role": "user", "content": "first question"}},
            {
                "type": "user",
                "isCompactSummary": True,
                "isVisibleInTranscriptOnly": True,
                "message": {
                    "role": "user",
                    "content": "This session is being continued from a previous conversation...",
                },
            },
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "answer"}],
                },
            },
        ]

        self.assertEqual(
            claude_transcript_blocks(entries),
            [("user", "first question"), ("assistant", "answer")],
        )


if __name__ == "__main__":
    unittest.main()
