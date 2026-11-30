# P5-04 / P5-05 — one approved route, zero retention by construction

Run: 2026-11-24T12:04:57.343672+00:00. No weights, no GPU and no vendor host: the only socket is the fake OpenAI-compatible server on 127.0.0.1 started by `scripts/p5_model_report.py`. Prompt text is counted, never printed.

## Route refusals

| Input | Result |
|---|---|
| route unset | refused: missing inference configuration: CDDW_MODEL_ROUTE, CDDW_MODEL_ENDPOINT, CDDW_MODEL_NAME |
| route azure_openai | refused: model route 'azure_openai' is not approved by P0-01 |
| route bedrock | refused: model route 'bedrock' is not approved by P0-01 |
| route vertex | refused: model route 'vertex' is not approved by P0-01 |
| https vendor URL | refused: the model endpoint 'https://api.openai.com' is not plain http; P0-01 permits only http on 127.0.0.1 or a private RFC1918/ULA address |
| public IP | refused: the model endpoint 'http://8.8.8.8:8000' is not on 127.0.0.1 or a private RFC1918/ULA address |
| hostname | refused: the model endpoint 'http://localhost:8000' names the host 'localhost'; an IP literal on 127.0.0.1 or a private RFC1918/ULA address is required |

## Loopback request trace

| Reading | Value |
|---|---|
| method | POST |
| path | `/v1/chat/completions` |
| `content-type` | application/json |
| body keys | messages, model, stream (exactly three) |
| `stream` | false |
| model | local-test-model |
| message roles | user |
| message text | elided (60 characters sent, not printed) |
| completion text | elided (15 characters parsed) |
| attempts | 1 |

## Failure traces

| Scenario | Error | Attempts |
|---|---|---|
| server 500 | the endpoint answered HTTP 500 | 1 |
| redirect 302 | the endpoint answered HTTP 302 and redirects are refused | origin 1, target 0 |

## Zero-retention posture

| Setting | Value |
|---|---|
| store | false |
| metadata | false |
| user_id | false |
| vendor_sdk | false |
| telemetry | false |
| fallback_route | false |
| request_body_logging | false |

## Tests

`tests/governance/test_inference.py` — 16 test functions (run by pytest, not by this script):

- `test_a_failure_is_not_retried`
- `test_a_known_route_value_is_the_only_accepted_one`
- `test_a_read_timeout_is_named_and_attempted_once`
- `test_a_redirect_is_refused_and_not_followed`
- `test_a_retention_flag_turns_on_refuses_startup`
- `test_a_vendor_route_cannot_build_a_client_even_from_raw_settings`
- `test_an_oversized_response_is_named_and_attempted_once`
- `test_errors_and_reprs_never_carry_the_prompt`
- `test_http_500_is_named_and_attempted_once`
- `test_loopback_and_private_endpoints_are_accepted`
- `test_loopback_server_completion_and_request_shape`
- `test_public_or_named_endpoints_are_refused_by_name`
- `test_request_carries_no_store_metadata_or_user_and_no_extra_fields`
- `test_route_unset_is_refused_and_all_missing_keys_are_named`
- `test_the_timeout_setting_is_optional_and_validated`
- `test_vendor_routes_are_refused_before_any_socket`

`tests/governance/test_inference_memo.py` — 8 test functions pin the accepted memo and its decision sentence.

## Limits

- No real vLLM: the server is a fake that returns a fixed completion.
- No GPU and no model weights; no latency or throughput figure is claimed.
- No vendor route is built, configured or contacted; the three refusals are the whole evidence that they are closed.
- No streaming and no tools/function calling; one non-streaming request shape.
- No model-quality claim: the parsed text is the fake server's constant.
- Result: passed — 18/18 checks.
