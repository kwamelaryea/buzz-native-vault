import unittest
from unittest.mock import patch

import buzz_vault_reader_acp_proxy as proxy
import vault_reader_mcp as mcp


class ProxyConfigTests(unittest.TestCase):
    def test_history_bytes_meets_buzz_agent_min_prompt_bytes(self):
        with patch.dict("os.environ", {"OPENAI_COMPAT_API_KEY": "test-key"}, clear=True):
            env = proxy.child_env()

        self.assertGreaterEqual(int(env["BUZZ_AGENT_MAX_HISTORY_BYTES"]), 1048576)


class ProjectStateDetailModeTests(unittest.TestCase):
    def test_project_state_defaults_to_compact_payload(self):
        result = mcp.project_state("chief of staff")

        self.assertEqual(
            set(result.keys()),
            {"top_priorities", "files_read", "blockers", "recommended_next_action"},
        )
        self.assertIsInstance(result["top_priorities"], list)
        self.assertIsInstance(result["files_read"], list)
        self.assertIsInstance(result["blockers"], list)
        self.assertIsInstance(result["recommended_next_action"], str)

    def test_project_state_full_detail_preserves_board_payload(self):
        result = mcp.project_state("chief of staff", detail="full")

        self.assertIn("current_state", result)
        self.assertIn("priorities", result)
        self.assertIn("last_session", result)
        self.assertIn("next_actions", result)

    def test_call_tool_passes_detail_argument(self):
        result = mcp._call_tool("project_state", {"project": "chief of staff", "detail": "full"})
        payload = result["content"][0]["text"]

        self.assertIn('"current_state"', payload)


if __name__ == "__main__":
    unittest.main()
