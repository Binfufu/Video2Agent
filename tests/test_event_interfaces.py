import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video2agent import cli
from video2agent.mcp_server import McpServer, _tool_definitions


class EventInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = McpServer(home=self.home)
        self.payload = {
            "ok": True, "video_id": "vid_demo", "duration_ms": 4000,
            "events": {"peaks_ms": [1150], "sounds": [{"ms": 1141}], "coverage": {"frames": 20}},
        }
        self.perceive = self.enterContext(patch("video2agent.perception.perceive", return_value=self.payload))

    def call(self, **kwargs):
        result = self.server.handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "video_perceive", "arguments": {"video_id": "vid_demo", **kwargs}},
        })["result"]
        self.assertEqual([block["type"] for block in result["content"]], ["text"])
        return json.loads(result["content"][0]["text"])

    def test_event_schema_and_dispatch(self):
        schema = next(t["inputSchema"] for t in _tool_definitions() if t["name"] == "video_perceive")
        self.assertEqual(schema["properties"]["events"]["type"], "boolean")
        self.assertEqual(schema["properties"]["track"]["type"], "string")
        self.assertEqual(schema["required"], ["video_id"])
        self.assertEqual(self.call(events=True, brief=True, start="1", end="1800ms"), self.payload)
        args = self.perceive.call_args.kwargs
        self.assertTrue(args["events"] and args["brief"])
        self.assertIsNone(args["track"])
        self.assertEqual((args["start_ms"], args["end_ms"]), (1000, 1800))

    def test_track_implies_review_in_both_interfaces(self):
        roi = "0,0,0.5,1"
        self.assertEqual(self.call(track="0.5,0.6", roi=roi), self.payload)
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["perceive", "vid_demo", "--home", str(self.home), "--json",
                               "--track", "0.5,0.6", "--roi", roi])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue()), self.payload)
        self.assertEqual(self.perceive.call_count, 2)
        for call in self.perceive.call_args_list:
            self.assertTrue(call.kwargs["events"])
            self.assertEqual(call.kwargs["roi"], roi)
            self.assertEqual(call.kwargs["track"], "0.5,0.6")

    def test_no_synthetic_shot_count_on_direct_review(self):
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["perceive", "vid_demo", "--home", str(self.home), "--events"])
        self.assertEqual(status, 0)
        self.assertIn("1150", output.getvalue())
        self.assertNotIn("shot(s)", output.getvalue())

    def test_invalid_and_incompatible_options_stop_before_analysis(self):
        for kwargs in [{"events": "true"}, {"track": " "}, {"track": 2},
                       {"track": "0.4,0.5", "compare_video_id": "vid_b"},
                       {"events": True, "compare_video_id": "vid_b"}]:
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.call(**kwargs)["error"]["code"], "E_ARGS")
        self.perceive.assert_not_called()
