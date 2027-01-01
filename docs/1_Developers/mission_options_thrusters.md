# Mission-options thruster models

With `SpacecraftModelInput 2`, `engine_type` selects the electric propulsion
model. These IDs are distinct from the mode numbers in propulsion libraries.

| Engine ID | Model | Power bounds |
| --- | --- | --- |
| 5 | Custom polynomial | Mission options |
| 6–13 | Built-in polynomial, from AEPS through PPS5000 high Isp | Built-in fit |
| 14 | 2D stepped throttle table | Mission options |
| 15 | 1D high-thrust set | Mission options |
| 16 | 1D high-Isp set | Mission options |
| 17 | Unsupported 2D polynomial, rejected at setup | — |

For IDs 14–16, set `ThrottleTableFile` to a populated table such as
`PPS5000.ThrottleTable`. Relative paths resolve under `HardwarePath`.
The shipped `empty.ThrottleTable` is a placeholder. Set
`engine_input_power_bounds` in kW per thruster to match the chosen table.
ID 14 also requires a fourth control (`u_command`) at each thrust step.
Check the decision vector before reusing a three-control initial guess.

The built-in BIT3 and PPS5000 fits (7, 12, 13) use watts. The spacecraft
factory converts their coefficients for evaluation in kW. Power bounds
remain in kW. The custom polynomial and hardware library formats are unchanged.

## Revisiting older results

Earlier versions could silently use AEPS for IDs 13–17 and evaluate IDs 7
and 12 with the wrong power units. Rerun affected missions before relying on
their performance or feasibility. Use ID 6 if the intended model was AEPS.

The `EMTG.thruster_models` CTest checks the lookup, factory and performance
evaluator, including both 1D sets and a change in the 2D command at fixed power.
