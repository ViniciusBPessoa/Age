"""Um DeepSeek de mentira: propõe sempre o mesmo plano de estudo."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLANO = {
    "subject": "Cálculo II",
    "topics": [
        {"name": "Integrais", "estimated_min": 120},
        {"name": "Séries", "estimated_min": 60, "prerequisites": ["Integrais"]},
    ],
    "include_reviews": False,
}
USO = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def resposta(pedido: dict) -> tuple[dict, str]:
    """`(delta, finish_reason)`."""
    ferramentas = {t["function"]["name"] for t in pedido.get("tools") or []}
    if pedido["messages"][-1]["role"] == "user" and "propose_study_plan" in ferramentas:
        chamada = {
            "index": 0,
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "propose_study_plan",
                "arguments": json.dumps(PLANO, ensure_ascii=False),
            },
        }
        return {"role": "assistant", "tool_calls": [chamada]}, "tool_calls"
    return {"role": "assistant", "content": "Preparei as sessões."}, "stop"


class Modelo(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        pedido = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        corpo, fim = resposta(pedido)
        self.send_response(200)
        if pedido.get("stream"):
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for escolha in (
                {"index": 0, "delta": corpo, "finish_reason": None},
                {"index": 0, "delta": {}, "finish_reason": fim},
            ):
                evento = {"choices": [escolha], "usage": USO}
                self.wfile.write(f"data: {json.dumps(evento)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        escolha = {"index": 0, "message": corpo, "finish_reason": fim}
        self.wfile.write(json.dumps({"choices": [escolha], "usage": USO}).encode())

    def log_message(self, *_args: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Modelo).serve_forever()  # noqa: S104
