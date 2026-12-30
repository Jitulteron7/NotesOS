"""The model layer (notesos/models.py): real requests, to a fake API on this machine."""

from __future__ import annotations

import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import allowed, yes
from notesos import keys, llm, models, setup, usage
from notesos.config import Config

NOTES = {"title": "T", "notes_markdown": "n", "key_points": ["k"], "frames": []}
CONTENT = [{"type": "text", "text": "Frame f1"},
           {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(b"\xff\xd8\xff-jpeg").decode()}},
           {"type": "text", "text": "<transcript>hi</transcript>"}]


def _claude_reply(text, stop="end_turn"):
    return {"id": "m", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "stop_reason": stop,
            "stop_sequence": None, "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 7,
                      "cache_creation_input_tokens": 3}}


def _claude_stream(reply) -> bytes:
    """The same reply as events: Claude is asked to stream when max_tokens is large."""
    text = reply["content"][0]["text"]
    events = [{"type": "message_start", "message": {**reply, "content": [], "stop_reason": None}},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
              {"type": "content_block_stop", "index": 0},
              {"type": "message_delta", "delta": {"stop_reason": reply["stop_reason"], "stop_sequence": None},
               "usage": {"output_tokens": 50}},
              {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _openai_reply(text, stop="stop"):
    return {"id": "c", "object": "chat.completion", "created": 1, "model": "m",
            "choices": [{"index": 0, "finish_reason": stop, "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050}}


@pytest.fixture
def api(monkeypatch):
    """A fake API. `api.replies` holds (status, body) in order; the last one repeats."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            with server.lock:
                server.got.append((self.path, dict(self.headers), body))
                status, reply = server.replies.pop(0) if len(server.replies) > 1 else server.replies[0]
            stream = status == 200 and body.get("stream")
            data = _claude_stream(reply) if stream else json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("content-type", "text/event-stream" if stream else "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.lock, server.got, server.replies = threading.Lock(), [], []
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for var in ("ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", server.url)
    monkeypatch.setattr(models, "RETRY_WAITS", (0, 0))
    yield server
    server.shutdown()
    server.server_close()


def _openai(api, **kw):
    return Config(model="openai:some-model", api_base=api.url + "/v1", **kw)


def _call(cfg, tmp_path=None):
    return llm._call(llm.make_client(cfg), cfg, llm.SYSTEM, CONTENT, llm.SectionNotes, log_dir=tmp_path, approval=allowed(call=1))


def test_claude_gets_the_same_request_as_a_batch(api, tmp_path):
    """_params is what NotesOS sent before Pydantic AI, and what a batch still sends."""
    api.replies = [(200, _claude_reply(json.dumps(NOTES)))]
    cfg = Config()
    assert _call(cfg, tmp_path).title == "T"
    _, _, sent = api.got[0]
    want = llm._params(cfg, llm.SYSTEM, CONTENT, llm.SectionNotes, 16000)
    assert sent["messages"] == want["messages"] and sent["system"][0]["text"] == want["system"].strip()
    assert (sent["model"], sent["max_tokens"]) == (want["model"], 16000)
    assert sent["output_config"]["effort"] == "medium" and sent["fallbacks"] == "default"

    def bare(x):  # Pydantic AI leaves out the schema's titles, which only repeat the field names
        if isinstance(x, dict):
            return {k: bare(v) for k, v in x.items() if not (k == "title" and isinstance(v, str))}
        return [bare(v) for v in x] if isinstance(x, list) else x

    assert bare(sent["output_config"]["format"]) == bare(want["output_config"]["format"])
    row, = usage.read(tmp_path)
    assert (row["input_tokens"], row["cache_read"], row["cache_write"], row["output_tokens"]) == (1000, 7, 3, 50)


def test_another_company_gets_images_and_a_format(api, tmp_path):
    api.replies = [(200, _openai_reply(json.dumps(NOTES)))]
    assert _call(_openai(api), tmp_path).key_points == ["k"]
    path, _, sent = api.got[0]
    assert path == "/v1/chat/completions" and sent["model"] == "some-model"
    assert sent["response_format"]["json_schema"]["schema"]["properties"].keys() == NOTES.keys()
    assert "data:image/jpeg;base64," in json.dumps(sent["messages"])
    assert usage.read(tmp_path)[0]["model"] == "openai:some-model"


def test_sections_in_parallel(api):
    """Each thread runs its own event loop, several calls each."""
    api.replies = [(200, _openai_reply(json.dumps(NOTES)))]
    cfg = _openai(api)
    client = llm.make_client(cfg)
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: llm._call(client, cfg, "s", CONTENT, llm.SectionNotes, approval=allowed(call=1)).title, range(12)))
    assert got == ["T"] * 12 and len(api.got) == 12


@pytest.mark.parametrize("claude", [True, False])
def test_a_cut_off_or_wrong_reply_is_asked_again(api, tmp_path, claude):
    make = _claude_reply if claude else _openai_reply
    cut = "max_tokens" if claude else "length"
    api.replies = [(200, make('{"title": "T', cut)), (200, make(json.dumps(NOTES)))]
    cfg = Config() if claude else _openai(api)
    assert _call(cfg, tmp_path).title == "T"
    limits = [b.get("max_tokens") or b.get("max_completion_tokens") for _, _, b in api.got]
    assert limits == [16000, 32000]
    assert len(usage.read(tmp_path)) == 2  # both are paid for
    api.replies = [(200, make('{"title": 1}'))]
    with pytest.raises(models.NotesError, match="valid notes after retrying"):
        _call(cfg)


@pytest.mark.parametrize("claude", [True, False])
def test_a_refused_key_says_so(api, claude):
    api.replies = [(401, {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}})]
    with pytest.raises(models.SignInError, match="bad key"):
        _call(Config() if claude else _openai(api))
    assert len(api.got) == 1


def test_busy_is_tried_again(api):
    api.replies = [(429, {"error": {"message": "slow down"}}), (200, _openai_reply(json.dumps(NOTES)))]
    assert _call(_openai(api)).title == "T"


def test_a_model_that_cannot_see_is_refused_before_paying(api):
    from pydantic_ai.models.test import TestModel

    blind = TestModel(profile={"supports_image_input": False})
    with pytest.raises(models.NotesError, match="can't read images"):
        llm._call(lambda: blind, _openai(api), "s", CONTENT, llm.SectionNotes, approval=allowed(call=1))


def test_model_names():
    def named(model, **kw):
        cfg = Config()
        cfg.update({**kw, "model": model})
        return cfg.provider, cfg.model, cfg.company

    assert named("claude-opus-5-5", provider="vertex") == ("vertex", "claude-opus-5-5", "vertex")
    assert named("vertex:claude-opus-5-5") == ("vertex", "claude-opus-5-5", "vertex")
    assert named("anthropic:claude-opus-5-5", provider="vertex") == ("anthropic", "claude-opus-5-5", "anthropic")
    assert named("gemini:x")[1:] == ("google:x", "google")
    assert named("vertex:gemini-x")[1:] == ("google-cloud:gemini-x", "google-cloud")
    assert named("bedrock:us.amazon.nova-pro-v1:0")[1:] == ("bedrock:us.amazon.nova-pro-v1:0", "bedrock")


def test_unknown_company_and_missing_key(monkeypatch, _no_saved_key):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(models.NotesError, match="isn't a company NotesOS knows"):
        models.connect(Config(model="nobody:x"))
    with pytest.raises(models.SignInError, match="notesos setup"):
        models.connect(Config(model="openai:x"))
    _no_saved_key["openai"] = "sk-saved-0123456789"
    models.connect(Config(model="openai:x"))


@pytest.mark.parametrize("model", ["bedrock:us.amazon.nova-pro-v1:0", "google:gemini-3.8-flash", "ollama:llava",
                                   "openrouter:openai/gpt-5.6-luna"])
def test_other_companies_connect(monkeypatch, _no_saved_key, model):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    _no_saved_key["google"] = _no_saved_key["openrouter"] = "a-saved-key-0123456789"
    models.connect(Config(model=model))


def test_prices():
    assert usage.price("claude-sonnet-5-5") == (2.0, 10.0)
    assert usage.price("openai:gpt-5.6-luna")[1] > 0  # from the list that ships with Pydantic AI
    assert usage.price("ollama:llava") == (0.0, 0.0)
    assert usage.price("openai:not-a-model") is None
    assert usage.price("openai:x", {"openai:x": [1, 2]}) == (1.0, 2.0)
    assert not llm.cost_plan(3, 3, Config(model="openai:not-a-model")).priced


def test_batches_are_for_claude(tmp_path, monkeypatch):
    from notesos.ingest import Source

    cfg = Config(model="openai:x", batch=True)
    src = Source(job_id="v", title="V", video_path=None, duration=60)
    section = {"index": 0, "start": 0, "end": 60, "segments": [{"start": 0, "end": 1, "text": "hi"}]}
    with pytest.raises(models.NotesError, match="only work with Claude"):
        llm.write_sections(src, [section], [], cfg, tmp_path, yes())


def test_setup_with_another_company(tmp_path, monkeypatch, _no_saved_key):
    import yaml

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NOTESOS_DIR", raising=False)
    sent, out = [], []
    monkeypatch.setattr(setup, "test_message", lambda cfg: sent.append((cfg.model, keys.find_key("openai"))))
    answers = iter(["4", "1", "gpt-x", "y", "1", "n"])  # another company, OpenAI, model, test it, next to video
    s = setup.Setup(ask=lambda q: next(answers), secret=lambda q: "sk-openai-0123456789", say=out.append,
                    which=lambda t: None if t == "tesseract" else f"/bin/{t}")
    s.cfg.provider = "anthropic"
    path = s.run()
    assert yaml.safe_load(path.read_text()) == {"model": "openai:gpt-x"}
    assert sent == [("openai:gpt-x", "sk-openai-0123456789")]
    assert _no_saved_key["openai"] == "sk-openai-0123456789"
    assert not any("0123456789" in line for line in out)
