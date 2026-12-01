# Architecture Practice Kit

What a solutions architecture practice hands every AI project team, so 20 projects are designed the
same careful way without 20 architects in every meeting. Bed Flow was designed with it; its `docs/`
folder is the worked example.

| Tool | Use it when | Time |
|---|---|---|
| [Agent-ready design standard](agent-ready-design-standard.md) | Starting any project that uses AI or that AI agents will build from | Read once; 1 page |
| [ADR template](adr-template.md) | Any decision that is hard to reverse, crosses teams, or touches patient safety, privacy or cost | 20–40 min per decision |
| [Design review checklist](design-review-checklist.md) | Before build starts, and again before go-live | 60–90 min review |

## How the practice runs

- **Design before development.** A project needs a one-page brief, a context and container diagram, its first ADRs and a failure-modes table before build starts. Small projects get a small version, not an exemption.
- **Reviews are teaching, not gates.** The reviewer's job is to leave the team able to answer the checklist themselves next time. Findings are written as questions with a suggested answer.
- **Decisions are public.** ADRs live in each repo and are indexed across the portfolio, so the next team can reuse a decision ("how do we handle at-least-once delivery?") instead of re-arguing it.
- **Patterns come from projects.** When three projects solve the same problem the same way, the practice writes it up as a reference pattern and adds it to this kit.
