"""Run with mcp-venv/bin/python -m unittest tests.test_mcp_year_died."""
import importlib.util
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec('mcp'), 'requires the MCP environment')
class DeathYearToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_null_is_distinct_from_omission(self):
        import mcp_server as bridge

        tool = next(t for t in await bridge.mcp.list_tools() if t.name == 'update_npc')
        field = tool.inputSchema['properties']['year_died']
        self.assertNotIn('default', field)
        self.assertIn({'type': 'null'}, field['anyOf'])
        with patch.object(bridge, '_api', return_value={'ok': True}) as api:
            for changes in ({'role': 'Page'}, {'year_died': None}, {'year_died': 488},
                            {'year_died': None, 'out_of_story': False}):
                with self.subTest(changes=changes):
                    api.reset_mock()
                    await bridge.mcp.call_tool('update_npc', {'npc_id': 'npc-test', **changes})
                    api.assert_called_once_with('PATCH', '/api/mcp/npc/npc-test', json=changes)
