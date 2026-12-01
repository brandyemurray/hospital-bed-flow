# Agent-ready design standard (one page)

AI coding agents now build much of what we design. A design is "agent-ready" when an agent, or a
new engineer, can build the right thing from it without guessing. The same qualities make designs
better for humans.

**1. Contracts before code.** Every interface has a machine-readable contract checked into the repo:
JSON Schema for events and tool inputs, OpenAPI for HTTP, SQL DDL for tables. Agents generate
against contracts; reviewers diff contracts.

**2. Decisions are written down where the code lives.** ADRs in `docs/adr/`, each stating the
decision in a checkable sentence ("an event changes a bed only if its source_seq is greater than
the bed's version"). If an agent can't find the rule, it will invent one.

**3. Properties, not just examples.** State the invariants and encode them as tests before build:
"any mix of duplicates and reordering yields the same board", "no ineligible bed is ever proposed",
"no tool can assign a bed". Agents are good at satisfying tests; give them the right ones.

**4. Seams are explicit.** Mark which components are deterministic and which are model-driven,
and what validates the model's output. Deterministic rules live in plain code with IDs (R01…),
so humans and models can cite them.

**5. Least-privilege tools.** Agent capabilities are a short list of typed tools with server-side
validation. Adding a capability means adding a reviewed tool, never widening database access.

**6. Every number traces to evidence.** Outputs that people act on (recommendations, summaries,
dashboards) cite their sources: rule IDs, record versions, model prediction IDs.

**7. Observable by design.** Name the SLIs in the design, propagate trace context across every
async hop, and make the system show its own freshness to users.

**8. Synthetic data first.** Ship a generator that reproduces the hard cases (bursts, duplicates,
late events, drift) so anyone can run the system and its tests without production data.

**Done means:** contracts, ADRs, invariant tests, a failure-modes table, SLOs, and a runnable
synthetic demo exist in the repo, and the design review checklist is answered.
