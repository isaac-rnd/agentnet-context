# Choosing a local encoder

AgentNet Context offers four choices behind the same CLI and MCP tools. Edit a trusted operator JSON file, then run `python -m agentnet -c /path/to/config.json sync`. A change to the provider, model, embedding port, document prefix or compact model digest causes a full vector rebuild. A query prefix change invalidates results without rebuilding document vectors. Keep one project per config and one user per index.

| provider | Where it runs | Use when |
|---|---|---|
| hash | In process, 768 signed features | The vocabulary is unknown or identifier-heavy. This is the default for new configs without an embedding port. |
| compact | In process, 32 learned dimensions | A small, known vocabulary bridges terms used by the business and in source code. No model server or NumPy is needed for inference. |
| ollama | Local HTTP, /api/embed | An operator has provisioned an embedding model in Ollama. |
| llamacpp | Local HTTP, /v1/embeddings | A local embedding server supports the OpenAI embedding response format, including input indices. This is the default when v0.1 configs specify embedding_port. |

## Tiny offline model

Try `python -m agentnet -c examples/semantic.json sync` followed by `python -m agentnet -c examples/semantic.json brief SHP-8 --as-of 2026-12-30`. The brief shows the approved policy independently of the provisional implementation, possible caller and configuration key. A similarity match cannot promote a rule or change the status to inspect.

The bundled model in agentnet/compact.json was trained from [20 groups of four original example phrases](../examples/terminology.json). It knows 176 terms. The encoder uses a shared, learned projection of binary word features, length normalization and a tanh activation. Training uses supervised contrastive loss, matched phrases in the same group, negatives from other groups, input dropout, seed 17 and 200 steps. Projection weights are stored as signed integer values in JSON. The SQLite index stores a separately quantized int8 vector per evidence unit.

This small bag-of-words model loses word order, ignores unknown terms and cannot reason about negation. It is a vocabulary demonstration. Pure out-of-vocabulary queries fall back to full-text results. For ranked search the compact similarity cutoff is 0.45. Other providers use a 0.05 candidate cutoff. [Requirement mapping](mapping.md) uses a separate score and margin check. Neither threshold is a confidence probability. Validate retrieval on your own task distribution before choosing a default.

### Train on terminology you control

Only training requires NumPy. Use Python 3.11+ in a dedicated environment. The output file must be new.

```sh
python -m pip install ".[train]"
python -m agentnet train examples/terminology.json ./my-vocabulary.json
```

Each group is a JSON list of related phrases. Include at least two groups, each with two or more phrases. Start with short domain phrases, code identifiers and common alternate names. The trainer accepts 2–256 groups, 2–16 phrases per group, 1,024 phrases in total and up to 8,192 informative terms. For example:

```json
[
  ["late parcel", "shipment delay", "deliveryOverdue"],
  ["billing reversal", "reimburse payment", "refundTransaction"]
]
```

Set `"provider": "compact"` and `"encoder_file": "my-vocabulary.json"` in your private config. The path is relative to the config. The vocabulary and training digest can reveal business information. Keep custom model files out of public repositories. Use a separate evaluation set and include difficult, near-neighbor terms.

## Local model servers

These examples show fields to merge into the config. Use the actual locally installed embedding model identifier. Never repoint an existing model alias at different weights without rebuilding the index. A response shape or dimension change aborts the operation. For an equal-dimension weight change, choose a new immutable model identifier and sync.

```json
{
  "provider": "ollama",
  "embedding_port": 11434,
  "model": "your-local-embedding-model",
  "embedding_batch_size": 8
}
```

```json
{
  "provider": "llamacpp",
  "embedding_port": 8081,
  "model": "your-local-embedding-model",
  "document_prefix": "passage: ",
  "query_prefix": "query: ",
  "embedding_batch_size": 8
}
```

Use prefixes only if the model expects them. Each HTTP batch has 1–32 items. AgentNet connects to 127.0.0.1 directly, never follows redirects and does not download models. The [Ollama adapter](https://docs.ollama.com/api/embed) disables input truncation. The [llama.cpp adapter](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) uses input indices to restore order. Keep responses below 8 MB by lowering the batch size for large vectors. An invalid response fails the request or refresh. No silent provider switch occurs.

The daemon receives authorized content in plaintext over loopback. Check that the daemon itself has no cloud forwarding enabled. Local embedding does not prevent a hosted coding client from receiving returned evidence. The optional tokenizer_port setting is independent and must support /tokenize for the target generation model. The included tests cover local HTTP contracts with mock servers. They do not validate any particular third-party model weights.

## How to check results

```sh
python tools/eval_retrieval.py
python tools/benchmark.py --files 1000 --repeats 5
```

[The vocabulary probe](retrieval.json) deliberately retrieves the second phrase from the first in each training group. It checks whether the stored model retained its training associations after quantization. No pair shares a term, which makes lexical search an intentionally weak control. The score does not measure held-out performance. [The Git benchmark](benchmark.json) measures local processing only. For a credible comparison, run equal-budget changes from pinned source snapshots with independent business acceptance tests, rejected changes, repeated tool calls and total cost per accepted patch.
