# analysis

Skills for understanding a problem statement before anything is built, and
helping the prompter understand it too: what behavior or functionality it
actually asks for, and how it decomposes into units of work.

Effort sets depth:

- **lite**: shallow. Take the problem roughly as stated and focus on
  efficient chunking, units of work that are clearly sequenced or
  parallelizable.
- **full** (default): read the code the request touches and ground units in
  it.
- **ultra**: deep. Dig into the underlying problem and how it relates
  to the implementation the model can actually see (code, data, docs), then
  propose units of work grounded in it.

| Skill | Purpose |
| --- | --- |
| [kip-decompose](kip-decompose/SKILL.md) | Understand a problem statement and break it into units of work |
| [kip-discovery](kip-discovery/SKILL.md) | Understand a written change: its size, reach, structural novelty and intent |

Add more as `analysis/<name>/SKILL.md`; `kip.py install` (see docs/install.md)
picks them up automatically.
