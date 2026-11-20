RAG is a technique that enables large language models (LLMs) to retrieve and incorporate new information from external data sources.

With RAG, LLMs first refer to a specified set of documents, then respond to user queries. These documents supplement information from the LLM's pre-existing training data.

RAG improves LLMs by incorporating information retrieval before generating responses. Unlike LLMs that rely on static training data, RAG pulls relevant text from databases, uploaded documents, or web sources.

RAG reduces the need to retrain LLMs with new data, saving on computational and financial costs.

RAG can reduce factual errors, but it does not solve all the problems. For example, LLMs can generate misinformation even when pulling from factually correct sources if they misinterpret the context.

RAG does not prevent hallucinations in LLMs; the LLM can still hallucinate around the source material in its response.

Source: https://en.wikipedia.org/wiki/Retrieval-augmented_generation

## Evidence

- **C1** (line 1) → S1
  - Quote: Retrieval-augmented generation ( RAG ) is a technique that enables large language models (LLMs) to retrieve and incorporate new information from external data sources.
  - Conditions: Wikipedia article; retrieved partial body. Definition is general and does not guarantee correctness.
- **C2** (line 3) → S1
  - Quote: With RAG, LLMs first refer to a specified set of documents, then respond to user queries. These documents supplement information from the LLM's pre-existing training data .
  - Conditions: Wikipedia article; retrieved partial body. Describes typical RAG flow, not a correctness guarantee.
- **C3** (line 5) → S1
  - Quote: RAG improves LLMs by incorporating information retrieval before generating responses. [ 4 ] Unlike LLMs that rely on static training data, RAG pulls relevant text from databases, uploaded documents, or web sources.
  - Conditions: Wikipedia article; retrieved partial body. Improvement is described, not quantified or guaranteed.
- **C4** (line 7) → S1
  - Quote: RAG also reduces the need to retrain LLMs with new data, saving on computational and financial costs.
  - Conditions: Wikipedia article; retrieved partial body. Benefit is stated generally; actual savings depend on implementation.
- **C5** (line 9) → S1
  - Quote: RAG can reduce factual errors, but it does not solve all the problems. For example, LLMs can generate misinformation even when pulling from factually correct sources if they misinterpret the context.
  - Conditions: Wikipedia article; retrieved partial body. Shows a failure mode, not a universal guarantee.
- **C6** (line 11) → S1
  - Quote: RAG does not prevent hallucinations in LLMs. According to Ars Technica , "It is not a direct solution because the LLM can still hallucinate around the source material in its response."
  - Conditions: Wikipedia article quoting Ars Technica; retrieved partial body. Explains why retrieval alone does not guarantee a correct answer.

- S1: <https://en.wikipedia.org/wiki/Retrieval-augmented_generation>; event: `event-5`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
