# Third-party content in this repository

The code of mathcite is under the Apache License 2.0 ([LICENSE](LICENSE)). This repository also
holds some content that others wrote. It stays under its own terms, given here. mathcite is not
affiliated with or endorsed by any of these projects and services.

Cards returned at run time are not listed here: each carries its own source, attribution and license.

## Shipped in the package

`src/mathcite/ai_results/catalog.json` lists results published in three repositories, all under the
Apache License 2.0 (the text in [LICENSE](LICENSE)). None of them has a NOTICE file. Titles,
abstracts, authors and theorem statements were extracted from their files by
`src/mathcite/ai_results/ingest.py` and converted to JSON; each entry links to where it is from.

| Repository | Commit |
| --- | --- |
| [openai/math](https://github.com/openai/math) | `231fff3d84657fd4e36282e32c099d048bbe6b68` |
| [anthropics/formal-math](https://github.com/anthropics/formal-math) | `6bb031d7ecd6f25331359cd20e5d4333f389da9b` |
| [google/gemini-math](https://github.com/google/gemini-math) | `9217eba52368cd368dbaf2632afbbd0f4f0ddbb2` |

## Test fixtures (in the repository, not in the package)

The `fixtures/` directories under `src/mathcite/` hold real answers of the services, recorded to
test against, some of them trimmed. Those named `synthetic-*` were written by hand.

| Fixtures | Content | Terms |
| --- | --- | --- |
| `verify/fixtures/happy.json` | The title and theorem blocks of the arXiv HTML of Mensah, [*Spectral Barron spaces arising from quantum harmonic analysis*](https://arxiv.org/abs/2509.14676v1), arXiv:2509.14676v1; the rest of the paper was cut | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `verify/fixtures/mathlib-*.json` | Single declarations from the [Mathlib docs](https://leanprover-community.github.io/mathlib4_docs/), cut from their pages | Apache-2.0, the Mathlib community |
| `verify/fixtures/zbmath-*.json` | Bibliographic records from [zbMATH Open](https://zbmath.org); reviews and other fields were cut | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), zbMATH Open |
| `adapters/stackexchange/fixtures/` | Four questions, with the answers the API sent along; see below | CC BY-SA, by the date of each post |
| `adapters/hexagon/fixtures/happy.json` | The record of Valen Venkatesh, *A counterexample to the Hirsch conjecture in dimension 14*, Hexagon 2611.01335 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `adapters/loogle/fixtures/` | Names, types and docstrings from Mathlib and Lean, as [Loogle](https://loogle.lean-lang.org) gives them | Apache-2.0, the Mathlib community and the Lean authors; the service's [terms](https://lean-lang.org/terms/) |
| `adapters/leansearch/fixtures/`, `adapters/theoremgraph/fixtures/` | Names and types from Mathlib, with descriptions by [LeanSearch](https://leansearch.net) and [TheoremGraph](https://www.theoremsearch.com/docs) | Mathlib: Apache-2.0. The services state no terms for their descriptions |
| `adapters/theoremsearch/fixtures/` | Single theorem statements with their sources, as [TheoremSearch](https://theoremsearch.com) gives them: from arXiv:1703.00771v2, arXiv:0910.4921v1, arXiv:1809.02020v3, arXiv:2509.14676v1 and one [ProofWiki](https://proofwiki.org) page | The authors' (2509.14676: CC BY 4.0; the others: arXiv's non-exclusive license); ProofWiki: CC BY-SA. TheoremSearch states no terms for its descriptions |

The Stack Exchange posts:

| Post | Asked by | License |
| --- | --- | --- |
| [Banach Fixed Point Theorem Proof](https://math.stackexchange.com/questions/4027208) | [Art of Juking](https://math.stackexchange.com/users/843540/art-of-juking) | CC BY-SA 4.0 |
| [Proof using Banach fixed point theorem](https://math.stackexchange.com/questions/1852587) | [Randy Randerson](https://math.stackexchange.com/users/36501/randy-randerson); answer by Tsemo Aristide | CC BY-SA 3.0 |
| [Contraction mapping with no fixed point](https://mathoverflow.net/questions/89670) | [Oleg](https://mathoverflow.net/users/7646/oleg); answer by Bill Johnson | CC BY-SA 3.0 |
| [Determining the behavior of a contraction mapping with undefined points](https://mathoverflow.net/questions/359824) | [user918212](https://mathoverflow.net/users/129192/user918212) | CC BY-SA 4.0 |

Is something of yours here that should not be, or credited wrongly? Please
[open an issue](https://github.com/libinyam/mathcite/issues), and it will be corrected or removed.
