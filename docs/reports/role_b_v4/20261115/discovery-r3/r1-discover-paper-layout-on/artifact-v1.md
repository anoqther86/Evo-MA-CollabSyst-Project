# Attention Is All You Need — Report

This report is based on the public arXiv abstract page for the paper, not the full PDF. The account below is limited to the abstract and publication metadata.

## Paper identification

- Title: Attention Is All You Need
- Authors: Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones, Aidan N. Gomez, Lukasz Kaiser, Illia Polosukhin
- arXiv identifier: 1706.03762
- Version cited: v7, last revised 2 Aug 2023
- Source: https://arxiv.org/abs/1706.03762v7

## Main architectural contribution

The paper proposes the Transformer, a new network architecture based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.

## Problem evaluated

The paper evaluates the Transformer on two machine translation tasks. The abstract reports 28.4 BLEU on WMT 2014 English-to-German and a single-model state-of-the-art BLEU score of 41.8 on WMT 2014 English-to-French after training for 3.5 days on eight GPUs. It also says the Transformer generalizes well to English constituency parsing with large and limited training data.

## Scope limitation

This report does not claim to have read the full paper. Details beyond the retrieved abstract and publication metadata are not included.

Source: https://arxiv.org/abs/1706.03762v7

## Evidence

- **C1** (line 15) → S1
  - Quote: We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.
  - Conditions: Abstract only; full paper not read.
- **C2** (line 19) → S1
  - Quote: Experiments on two machine translation tasks show these models to be superior in quality while being more parallelizable and requiring significantly less time to train. Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles by over 2 BLEU. On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.
  - Conditions: Abstract only; full paper not read.
- **C3** (line 19) → S1
  - Quote: We show that the Transformer generalizes well to other tasks by applying it successfully to English constituency parsing both with large and limited training data.
  - Conditions: Abstract only; full paper not read.
- **C4** (line 8) → S1
  - Quote: Authors: Ashish Vaswani , Noam Shazeer , Niki Parmar , Jakob Uszkoreit , Llion Jones , Aidan N. Gomez , Lukasz Kaiser , Illia Polosukhin
  - Conditions: Publication metadata from arXiv abstract page.

- S1: <https://arxiv.org/abs/1706.03762v7>; event: `event-2`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
