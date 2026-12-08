# How Retrieval-Augmented Generation Works

**Source:** demo-lecture.mp4  
**Channel:** Notes OS demo  
**Length:** 14:20  
**Notes made:** 2026-12-08

## TL;DR

Language models only know their training data, so RAG looks up relevant passages for each question and gives them to the model as an open book. The lecture walks through the pipeline, how chunk size and overlap change what the search can find, and how to test the search and the answer separately.

## Key takeaways

- RAG answers from passages retrieved at question time instead of from the model's memory.
- Updating the document store updates the answers, with no retraining.
- Chunk size trades precision against context; about 500 tokens is a sensible starting point.
- Tell the model to answer only from the passages, or it will fall back on memory.
- Check retrieval hit rate first: a passage that isn't retrieved can't be fixed by a better prompt.

## Contents

1. [Why models need outside knowledge](#1-why-models-need-outside-knowledge) — `0:00`
2. [The retrieval pipeline](#2-the-retrieval-pipeline) — `3:35`
3. [Chunking and embeddings](#3-chunking-and-embeddings) — `8:25`
4. [Checking the answers](#4-checking-the-answers) — `12:25`

## 1. Why models need outside knowledge

`0:00`

A language model only knows what was in its training data, and that data stops at a cutoff date. Ask it about last week's release notes or your company's refund policy and it either admits it doesn't know or, worse, makes something up.

![Title slide: giving language models an open book](images/f001.jpg)
*Title slide: giving language models an open book* — `0:12`

**Retrieval-augmented generation (RAG)** gives the model an open book. Before it answers, the system looks up relevant passages and pastes them into the prompt, so the model answers *from those passages* instead of from memory.

The speaker names two benefits:

- **Freshness.** Update the document store and the answers change. No retraining.
- **Traceability.** Every answer can point at the passages it was based on, so a reader can check it.

> **Key points**
> - Models only know their training data, which has a cutoff
> - RAG looks up passages first and answers from them
> - Updating documents updates answers without retraining

## 2. The retrieval pipeline

`3:35`

Retrieval has two phases. Indexing happens once, offline. Retrieval happens on every question.

![The retrieval pipeline from question to answer](images/f002.jpg)
*The retrieval pipeline from question to answer* — `4:06`

1. **Embed the question.** An embedding model turns the question into a vector, a list of numbers that places it near texts with a similar meaning.
2. **Search the vector store.** Find the stored passages whose vectors are closest to the question's.
3. **Keep the top *k*.** Four to eight passages is typical. More adds noise and cost.
4. **Build the prompt.** Put the passages first, then the question, and tell the model to answer only from them.
5. **Answer, with sources.** Return the answer along with which passages were used.

> The most common mistake is skipping step 4's instruction. Without "answer only from the passages", models happily fall back on memory.

> **Key points**
> - Index once offline, retrieve on every question
> - Embeddings place similar meanings close together
> - Tell the model to answer only from the passages

## 3. Chunking and embeddings

`8:25`

Documents are split into **chunks** before they are embedded. The split decides what the search can find.

![Indexing and answering in a few lines](images/f003.jpg)
*Indexing and answering in a few lines* — `8:52`

- **Small chunks** (about 100 tokens) match precisely but lose the surrounding context.
- **Large chunks** (2,000 tokens) keep context but dilute the match with unrelated text.
- **Overlap** of 10% repeats the end of one chunk at the start of the next, so a sentence cut in half is still found.

![Answer quality by chunk size (illustrative)](images/f004.jpg)
*Answer quality by chunk size (illustrative)* — `10:10`

In the speaker's test, about 500 tokens gave the best answers. Treat that as a starting point and measure on your own documents.

> **Key points**
> - Chunk size trades precision against context
> - Overlap keeps sentences that were cut at a boundary
> - About 500 tokens is a starting point; measure on your own data

## 4. Checking the answers

`12:25`

A RAG system can fail in the search or in the answer, so test them separately.

| What to check | How | Failure looks like |
|---|---|---|
| **Retrieval hit rate** | For 50 known questions, is the right passage in the top *k*? | The answer is missing from the passages shown to the model |
| **Faithfulness** | Does every claim in the answer appear in the passages? | A confident answer that no passage supports |
| **Freshness** | Change a document, ask again | The old answer comes back |

Start with the hit rate. If the right passage isn't retrieved, no prompt can fix it.

> **Key points**
> - Test the search and the answer separately
> - Start with retrieval hit rate on questions you know
> - If the right passage isn't retrieved, prompt changes won't help

## Glossary

- **RAG** — Retrieval-augmented generation: look up passages first, then answer from them.
- **Embedding** — A vector of numbers that places a text near others with a similar meaning.
- **Vector store** — A database that finds the stored vectors closest to a query vector.
- **Chunk** — A piece of a document, sized for embedding and retrieval.
- **Top-k** — The k closest passages the search returns for a question.
- **Faithfulness** — Whether every claim in an answer is supported by the retrieved passages.

## Review questions

1. Why does RAG not need retraining when a document changes?
   <details><summary>Answer</summary>The document is looked up at question time, so a change to the store changes the next answer.</details>

2. What goes wrong with very small chunks? With very large ones?
   <details><summary>Answer</summary>Small chunks lose context; large chunks dilute the match with unrelated text.</details>

3. Why is the 'answer only from the passages' instruction important?
   <details><summary>Answer</summary>Without it the model may fall back on memory and ignore the retrieved passages.</details>

4. Which should you measure first, retrieval or answers, and why?
   <details><summary>Answer</summary>Retrieval: if the right passage isn't found, no prompt change can fix the answer.</details>
