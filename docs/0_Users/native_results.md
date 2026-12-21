# Native scientific results

`PyEMTG.Results` requires only Python's standard library. Import
`EMTGResultParser` and call `parse(path, failure_file=False)` to obtain a
`ParsedEMTGResult`. The native output and parser behavior are preserved;
`complete`, `feasible`, and `failure_reason` remain distinct.
The historical `OuterLoop.evaluator` parser import remains a re-export.

`artifact_inventory({"emtg-output": output_path, "options": options_path})`
returns the versioned `emtg-artifacts/v1` inventory: artifact roles, names,
sizes, SHA-256 hashes, explicit missing entries, native event-table units,
and per-journey frame/central-body declarations. Unknown context is null or
empty. Supply a time system only when known from the run's inputs; the
inventory does not infer a central body, target, objective, or convert frames.
Native files are never rewritten by inventory or result parsing.

OuterLoop continues to own optional search, continuation, checkpoints, and
computational caches. Evaluations return their native artifacts. Callers own
publication, application metadata, and translation into service formats, and
perform these operations after evaluation. No service is required by EMTG.

## Comparing dry-mass studies

EMTG minimizes the reported objective `J`. For dry mass `m` in kilograms after
propellant margins, objectives 17, 18 and 19 use `-m`, `-log10(1 + m)` and
`-ln(1 + m)`, respectively, with the same positive mass scale. All three
prefer higher dry mass. Compare the mass in kilograms across objective types
because their `J` values use different scales.

Community Edition 9.2.0 applied the opposite sign to objectives 18 and 19.
Re-optimize studies that used either objective with that release. Negating
the saved value of `J` cannot recover the trajectory a corrected run would find.

## Interpreting initial impulse

With `objective_type 25`, EMTG minimizes the first departure's impulse
magnitude in km/s. For ephemeris-pegged launch/direct insertion and free-point
direct insertion, `J` is the magnitude of the outgoing velocity asymptote.
For periapse launch, `J` is the outgoing hyperbolic excess speed (`VINFout`).
Other first departures lack the required decision variable. EMTG reports
the unsupported departure and exits with solver error code `4` before
optimization starts.
