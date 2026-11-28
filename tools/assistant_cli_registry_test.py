"""Actual pinned CLI, fake loopback Responses provider, zero real inference.

The control deliberately removes the model/catalog pin to show sensitivity to
the old configuration. No native tool is requested or executed. No account home is read.
This is not authenticated-OpenAI-provider or OS/file-read isolation proof.
"""
import hashlib
import http.server
import json
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "viewer"))
import assistant_codex as A


def names(tools):
    found = []
    for tool in tools:
        if tool.get("type") == "namespace":
            found.extend(names(tool.get("tools", [])))
        else:
            name = tool.get("name") or (tool.get("function") or {}).get("name")
            if isinstance(name, str):
                found.append(name)
    return sorted(found)


class Fixture(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        data = json.loads(raw)
        self.server.observed.append({
            "model": data.get("model"), "tools": names(data.get("tools", [])),
            "authorization_present": bool(self.headers.get("Authorization")),
            "request_sha256": hashlib.sha256(raw).hexdigest()})
        message = {"id": "msg_fixture", "type": "message", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": "OFFLINE_FIXTURE_COMPLETE", "annotations": []}]}
        response = {"id": "resp_fixture", "object": "response", "created_at": 1,
                    "status": "completed", "output": [message],
                    "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}}
        events = [
            {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}},
            {"type": "response.output_item.added", "output_index": 0,
             "item": {**message, "status": "in_progress", "content": []}},
            {"type": "response.output_text.delta", "item_id": message["id"], "output_index": 0,
             "content_index": 0, "delta": "OFFLINE_FIXTURE_COMPLETE"},
            {"type": "response.output_item.done", "output_index": 0, "item": message},
            {"type": "response.completed", "response": response}]
        payload = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main():
    # Refusal remains a failure/not-run, never a synthetic substitute for a CLI.
    try:
        native = A.codex_argv0()[0]
    except A.AssistantError as exc:
        print("NOT_RUN: " + str(exc))
        return 2
    receipt = {"real_inference_requests": 0, "auth_source": "fresh-empty-home-no-credentials",
               "scope": "loopback custom-provider native registry only", "cases": []}
    with tempfile.TemporaryDirectory(prefix="pine-cli-registry-") as td:
        root = Path(td)
        work = root / "empty-cwd"
        work.mkdir()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        server.observed = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # The ONLY transport difference is explicit local provider/auth override.
        overrides = ["-c", 'model_provider="offline_fixture"',
                     "-c", 'model_providers.offline_fixture.name="Offline fixture"',
                     "-c", 'model_providers.offline_fixture.base_url="http://127.0.0.1:%d/v1"' % server.server_port,
                     "-c", 'model_providers.offline_fixture.wire_api="responses"',
                     "-c", 'model_providers.offline_fixture.requires_openai_auth=false',
                     "-c", 'model_providers.offline_fixture.request_max_retries=0',
                     "-c", 'model_providers.offline_fixture.stream_max_retries=0']
        try:
            for label, model in (("source-pinned", None), ("deliberate-legacy-model-control", "gpt-5.5")):
                home = root / label
                home.mkdir()
                argv = A.chat_argv(str(work))[:-1] + overrides
                if model:
                    argv[argv.index("-m") + 1] = model
                    index = next(i for i, value in enumerate(argv) if value.startswith("model_catalog_json="))
                    del argv[index - 1:index + 1]
                argv.append("-")
                before = len(server.observed)
                rc, raw = A._run(argv, str(home), 40, stdin_bytes=b"Return the offline fixture completion.",
                                 cwd=str(work), capture=A.CHAT_CAPTURE)
                answer, errors, complete = A.parse_answer(raw.decode("utf-8", "replace"))
                requests = server.observed[before:]
                case = {"label": label, "returncode": rc, "completed": complete,
                        "answered": bool(answer), "error_count": len(errors), "requests": requests,
                        "stdout_sha256": hashlib.sha256(raw).hexdigest()}
                receipt["cases"].append(case)
                print(json.dumps({"case": label, "observed_model": requests[0]["model"] if requests else None,
                                  "observed_tools": requests[0]["tools"] if requests else [], "returncode": rc}))
                assert rc == 0 and complete and answer and not errors, label + " CLI completion"
                assert len(requests) == 1 and not requests[0]["authorization_present"], label + " unauthenticated loopback only"
                expected = "gpt-5.5" if model else "gpt-6.1-sol"
                assert requests[0]["model"] == expected, label + " requested exact model"
                if model:
                    assert set(requests[0]["tools"]) == {"apply_patch", "request_user_input"}, "control registry sensitivity"
                else:
                    assert requests[0]["tools"] == [], "pinned native registry must be empty"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
        receipt["native_sha256"] = A.assistant_cli_pin._sha256(native)
    print(json.dumps(receipt, sort_keys=True))
    print("assistant_cli_registry_test: 8 checks passed; zero real inference/native tool dispatch")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
