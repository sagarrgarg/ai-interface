"""The one adapter for every model (2026-12-14, AI Interface on Frappe Flow): requests go out through LiteLLM, which
Frappe v16.65 ships with Flow, in the OpenAI chat-completions format, with the key and base of the Flow Model the router
chose (services/flow_models.py). LiteLLM speaks each vendor's own protocol underneath (OpenAI, Anthropic, Gemini,
OpenRouter, Groq, Mistral, DeepSeek, Ollama…), so there is no vendor code here; the answer, tool calls, tokens and
LiteLLM's cost (USD, None when LiteLLM has no price for the model) come back as a ProviderResponse.
"""

import base64
import json


from ai_interface.providers.base import (
	BaseProvider,
	CompletionRequest,
	ProviderHTTPError,
	ProviderResponse,
	ToolCall,
)

MEDIA_SIGNATURES = (
	(b"\x89PNG\r\n\x1a\n", "image/png"),
	(b"\xff\xd8", "image/jpeg"),
	(b"GIF8", "image/gif"),
	(b"%PDF", "application/pdf"),
)


def _strict_ready(schema) -> bool:
	if not isinstance(schema, dict):
		return False
	if schema.get("type") == "object":
		props = schema.get("properties") or {}
		if schema.get("additionalProperties") is not False or set(schema.get("required") or []) != set(props):
			return False
		return all(
			_strict_ready(p)
			for p in props.values()
			if isinstance(p, dict) and p.get("type") in ("object", "array")
		)
	if schema.get("type") == "array":
		return (
			_strict_ready(schema.get("items") or {})
			if (schema.get("items") or {}).get("type") in ("object", "array")
			else True
		)
	return True


class LiteLLMProvider(BaseProvider):
	def chat(
		self,
		messages: list[dict],
		model: str,
		max_tokens: int,
		temperature: float = 0.7,
		credential: str = "",
		auth_type: str = "API Key",
		api_base_url: str = "",
		timeout: int = 120,
	) -> ProviderResponse:
		payload = {
			"model": model,
			"messages": messages,
			"max_tokens": max_tokens,
			"temperature": temperature,
		}
		data = self._post(payload, credential, api_base_url, timeout)
		return self._to_response(data, model)

	def vision(
		self,
		messages: list[dict],
		images: list[bytes],
		model: str,
		max_tokens: int,
		credential: str = "",
		auth_type: str = "API Key",
		api_base_url: str = "",
		timeout: int = 120,
	) -> ProviderResponse:
		system_msg = None
		user_text = ""
		for msg in messages:
			if msg["role"] == "system":
				system_msg = msg["content"]
			elif msg["role"] == "user":
				user_text = msg["content"]

		content: list[dict] = []
		for img_bytes in images:
			media_type = self._detect_media_type(img_bytes)
			encoded = base64.b64encode(img_bytes).decode()
			content.append(
				{
					"type": "image_url",
					"image_url": {"url": f"data:{media_type};base64,{encoded}"},
				}
			)
		content.append({"type": "text", "text": user_text})

		vision_messages: list[dict] = []
		if system_msg:
			vision_messages.append({"role": "system", "content": system_msg})
		vision_messages.append({"role": "user", "content": content})

		payload = {
			"model": model,
			"messages": vision_messages,
			"max_tokens": max_tokens,
		}
		data = self._post(payload, credential, api_base_url, timeout)
		return self._to_response(data, model)

	FEATURES = frozenset({"system", "json", "tools", "effort"})

	def complete(
		self,
		request: CompletionRequest,
		credential: str = "",
		auth_type: str = "API Key",
		api_base_url: str = "",
		timeout: int = 120,
	) -> ProviderResponse:
		messages = []
		system = "\n\n".join(b["text"] for b in request.system if b.get("text"))
		if system:
			messages.append({"role": "system", "content": system})
		messages.extend(request.messages)
		payload: dict = {"model": request.model, "messages": messages, "max_tokens": request.max_tokens}
		if request.output_schema:
			payload["response_format"] = {
				"type": "json_schema",
				"json_schema": {
					"name": "output",
					"schema": request.output_schema,
					# Strict mode needs additionalProperties false and every property required;
					# otherwise the vendor refuses the request. Validation happens in the caller anyway.
					"strict": _strict_ready(request.output_schema),
				},
			}
		if request.effort:
			# LiteLLM's name for it; "xhigh" / "max" are the highest a model takes here
			payload["reasoning_effort"] = {"xhigh": "high", "max": "high"}.get(request.effort, request.effort)
		if request.tools:
			payload["tools"] = [
				{
					"type": "function",
					"function": {
						"name": t["name"],
						"description": t.get("description", ""),
						"parameters": t["input_schema"],
					},
				}
				for t in request.tools
				if not t.get("type")  # vendor server tools have no equivalent here
			]
		data = self._post(payload, credential, api_base_url, timeout)
		choice = (data.get("choices") or [{}])[0]
		message = choice.get("message") or {}
		calls = []
		for c in message.get("tool_calls") or []:
			fn = c.get("function") or {}
			try:
				args = json.loads(fn.get("arguments") or "{}")
			except ValueError:
				args = {}
			calls.append(ToolCall(id=c.get("id", ""), name=fn.get("name", ""), input=args))
		if calls:
			usage = data.get("usage") or {}
			response = ProviderResponse(
				content=message.get("content") or "",
				input_tokens=usage.get("prompt_tokens") or 0,
				output_tokens=usage.get("completion_tokens") or 0,
				model=data.get("model") or request.model,
				raw_response=data,
			)
		else:
			response = self._to_response(data, request.model)
		finish = choice.get("finish_reason") or ""
		response.stop_reason = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}.get(
			finish, finish
		)
		response.tool_calls = calls
		cached = ((data.get("usage") or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0
		# prompt_tokens already includes the cached ones: count them once, at the cache rate.
		response.input_tokens = max(0, (response.input_tokens or 0) - cached)
		response.cache_read_tokens = cached
		response.assistant_message = {
			k: v for k, v in message.items() if k in ("role", "content", "tool_calls")
		}
		response.assistant_message.setdefault("role", "assistant")
		return response

	def tool_results_message(self, results: list[dict]) -> list:
		# One "tool" message per call in this format.
		return [{"role": "tool", "tool_call_id": r["id"], "content": r["content"]} for r in results]

	def fetch_models(self, credential: str = "", auth_type: str = "API Key", api_base_url: str = "") -> list[dict]:
		"""Models are Flow Models (added in the desk), never discovered here."""
		return []

	def _post(self, payload: dict, credential: str, api_base_url: str, timeout: int) -> dict:
		"""One LiteLLM call; the answer as a plain dict with LiteLLM's cost (USD, None when it has no price)."""
		import litellm

		try:
			response = litellm.completion(**payload, api_key=credential or None, api_base=api_base_url or None,
										  timeout=timeout, drop_params=True)  # fmt: skip
		except Exception as e:
			# LiteLLM's exceptions carry the vendor's HTTP status; the caller classifies by it, never by the text
			raise ProviderHTTPError(str(e), getattr(e, "status_code", None), str(e)[:500]) from e
		data = response.model_dump() if hasattr(response, "model_dump") else dict(response)
		try:
			cost = litellm.completion_cost(completion_response=response)
		except Exception:
			cost = None
		data["cost_usd"] = cost
		return data

	def _to_response(self, data: dict, requested_model: str) -> ProviderResponse:
		choices = data.get("choices") or []
		if not choices:
			raise ProviderHTTPError(f"Response contained no choices: {str(data)[:500]}")

		message = choices[0].get("message") or {}
		content = message.get("content")

		# Reasoning models may return content as a list of typed parts.
		if isinstance(content, list):
			content = "".join(p.get("text", "") for p in content if isinstance(p, dict))

		# A reasoning model writes "reasoning_content" first and only fills
		# "content" once it has finished thinking. Hit the token ceiling before
		# that and the reply is empty — silently returning "" would leave the
		# caller with nothing and no idea why, so name the cause.
		if not content and choices[0].get("finish_reason") == "length":
			if message.get("reasoning_content"):
				raise ProviderHTTPError(
					f"{requested_model} used its entire max_tokens budget on reasoning and "
					"produced no answer. Raise max_tokens for this model."
				)
			raise ProviderHTTPError(
				f"{requested_model} returned an empty response truncated at max_tokens. Raise max_tokens."
			)

		usage = data.get("usage") or {}
		return ProviderResponse(
			content=content or "",
			input_tokens=usage.get("prompt_tokens") or usage.get("input_tokens") or 0,
			output_tokens=usage.get("completion_tokens") or usage.get("output_tokens") or 0,
			model=data.get("model") or requested_model,
			raw_response=data,
		)

	def _detect_media_type(self, img_bytes: bytes) -> str:
		for signature, media_type in MEDIA_SIGNATURES:
			if img_bytes[: len(signature)] == signature:
				return media_type
		if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
			return "image/webp"
		return "image/jpeg"
