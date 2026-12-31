# Measure the cost of an accepted patch

A short agent run can produce a patch the reviewer rejects. Keep all attempts in the cost numerator and count only independently accepted patches in the denominator. Run a separate study per client and model. This preview includes a local importer, blind review workflow and synthetic integration tests. It has no published live savings result.

For Codex use the [single-turn JSONL procedure](verification.md) with --client codex. The OTLP setup below applies to Claude Code and Copilot.

## Prepare two comparable runs

Use a trusted Git checkout and a new private destination outside that repository. The following commands use a POSIX shell. Replace the example task with a fixed request, acceptance suite and business conditions for your project.

```sh
umask 077
python tools/trials.py prepare ../project ../study --task "Apply the reviewed return window" --model "$MODEL" --client claude-code --pairs 2
mkdir ../study/telemetry
```

Use copilot for a separate study. Set MODEL to the exact identifier reported in client telemetry. The preparer creates detached clones at one revision, alternating run order. Start fresh sessions with equivalent model, permissions, effort and tool limits. Enable AgentNet only in the agentnet arm. Follow [client setup](clients.md) for each isolated index. Keep prompts, review materials and traces outside indexed roots.

## Prepare the public project suite

For repeatable tasks on Humanize 4.11.0, More Itertools 10.5.0 and python-slugify 8.0.4, use the [replay prerequisites](replay.md) and run the following commands from AgentNet. Use a model ID that each respective client reports in its telemetry.

```sh
python tools/fetch_releases.py ../release-inputs
python tools/client_suite.py prepare ../release-inputs ../claude-suite --client claude-code --model "$CLAUDE_MODEL" --pairs 2
python tools/client_suite.py prepare ../release-inputs ../copilot-suite --client copilot --model "$COPILOT_MODEL" --pairs 2
```

Each suite contains one trial directory per verified release. Read the fixed task in trial.json and use the same text in each arm. Each directory already has a telemetry folder. Follow the rest of this guide per project. Use fresh settings so no hook, profile, or MCP server reaches the native control. Do not expose the reference patches or acceptance scripts to the clients. The preparer creates clean detached Git clones. It does not launch a client.

After blinding, a reviewer can apply each anonymous patch to an independent clean copy of the matching release. In a disposable environment without secrets, run the corresponding acceptance command and the upstream suite before grading.

```sh
python tools/client_suite.py check humanize-4.11.0 ../review-copy
```

Replace the project and path for each review. The check executes code from the supplied checkout. The v1.0 local replay verified that all three reference changes passed these checks and 1,366 upstream tests passed with one skip. Neither branded client was available for a paid trial. No dollar savings are inferred from this replay.

## Capture usage locally

Use a separate, authorized OpenTelemetry export per checkout. Keep raw logs private. Even default signals may contain identifiers or source material. Avoid prompt, tool-content and raw body capture. Honor organization-managed collection settings. Use a dedicated local collector or a permitted export from your existing collector. Avoid mixing unrelated activity.

For a local OpenTelemetry Collector Contrib installation, the following example binds the receiver to loopback. Put this configuration in a private, empty working directory for one run. Validate it with your installed collector and start it before launching the client. Use fresh output files each time.

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:14318
exporters:
  file/requests:
    path: ./requests.jsonl
    format: json
  file/roots:
    path: ./roots.jsonl
    format: json
service:
  pipelines:
    logs:
      receivers: [otlp]
      exporters: [file/requests]
    traces:
      receivers: [otlp]
      exporters: [file/roots]
```

```sh
otelcol-contrib validate --config collector.yaml
otelcol-contrib --config collector.yaml
```

In a separate terminal at the trial checkout, run one of the following commands for the appropriate client. Use an isolated shell without unrelated telemetry credentials or inherited endpoint overrides. Review the official client settings below. Check that the expected signal actually arrives.

```sh
CLAUDE_CODE_ENABLE_TELEMETRY=1 OTEL_LOGS_EXPORTER=otlp OTEL_METRICS_EXPORTER=none OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:14318 claude
COPILOT_OTEL_ENABLED=true OTEL_EXPORTER_OTLP_PROTOCOL=http/json OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:14318 copilot
```

Finish the task, exit the client and allow the collector to flush. Copy the appropriate file to the study telemetry directory under the checkout name, for example 01-native.jsonl or 01-agentnet.jsonl. Repeat for every checkout. Keep retries in the same file. Preserve all files and checkouts until the report completes.

| Client | File | Required selection |
|---|---|---|
| Claude Code | requests.jsonl | API request log events with session.id, model and request ID or timestamp and sequence |
| Copilot | roots.jsonl | Root invoke_agent spans with trace and span IDs, gen_ai.conversation.id and gen_ai.request.model |

The importer accepts uncompressed OTLP JSON or newline-delimited OTLP JSON, up to 32 MB per checkout and 50,000 selected events per study. It rejects mixed models, reused sessions across runs and duplicate events. Use a single model without model switching or auxiliary models for this protocol. A native client debug log or a transcript is a different format. Copilot child chat spans are skipped. Claude estimated API spend and Copilot AI units remain separate from paid charges.

## Review before unblinding

Stage intentional new files and leave changes uncommitted in the trial clones. Do not modify them after blinding.

```sh
python tools/measure_trials.py blind ../study
```

The command fingerprints usage and patch files and creates the audit directory. Give only the review subdirectory and the independent acceptance instructions to the reviewer. Keep the assignments private.

1. The reviewer runs independent checks on separate copies, checks business behavior, enters a reviewer label and fills accepted in audit/review/grades.json. Reject empty patches.
2. A separate operator enters an operator label and fills audit/charges.json. Provide unique receipt references and actual attributable amounts as USD strings for every attempt. Use JSON null for the charges field of any run with unknown cost. Never invent per-task subscription charges.
3. In ledger.json, enter setup_usd per arm as decimal strings or null. Set tool_calls, retries and review_seconds for every run. Set used to true only when the integration was actually called. Keep accepted and charges null and events empty. These come from the other inputs. Mark practice data with a top-level synthetic flag set to true.

```sh
python tools/measure_trials.py report ../study
```

The report checks the original trial, working diffs, blind patches, event projections and receipt uniqueness. It includes failed attempts and unused integrations. It leaves savings_percent null for unknown billing or setup, zero acceptances in either arm, or a zero native rate. Usage per accepted patch includes work spent on rejected attempts. A missing counter stays unknown.

The operator is responsible for matching traces to checkouts and for completeness. Hashes detect changes against the local records. They cannot independently establish the origin of billing, identity of reviewers, or authenticity of telemetry. Report task mix, acceptance counts and sample size alongside any savings. Do not publish raw trial directories.

## Check the importer offline

```sh
python -m unittest tests.test_measure -v
```

These tests create real Git diffs and use synthetic client events and grades. They cover missing billing, rejected changes, repeated sessions, child-span double counting, altered telemetry and altered checkouts. They do not launch or charge a coding client.

## Signal references

- [Claude Code monitoring](https://code.claude.com/docs/en/monitoring-usage)
- [Copilot OpenTelemetry](https://docs.github.com/en/copilot/reference/enterprise-administrators/opentelemetry-reference)
- [OpenTelemetry Collector file exporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/fileexporter)
- [Cost accounting and manual ledger](ledger.md)
