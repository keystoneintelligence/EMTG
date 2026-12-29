# Zero-speed launch coordinates

For an ephemeris-pegged launch, changing either launch angle changes velocity
in proportion to excess speed. Both angle columns vanish at zero speed.
A solver moving the speed off its lower bound can then inherit an arbitrary
direction from the input file.

EMTG now represents that launch by three Cartesian velocity increments in
km/s when all the following conditions hold.

- The first event is an ephemeris-pegged launch with a launch vehicle or
  fixed initial mass. It allows zero speed and a positive maximum speed.
- The right ascension range covers a full circle. The effective declination
  bounds are symmetric about the equator with positive width.
- The run is a direct optimization or seeded basin hopping in Optimize mode
  with an unfrozen launch. It has a complete seed in the usual speed,
  right ascension and declination coordinates. A nonzero speed retains its
  direction and must have a declination within the launch interval.
- Speed is at most the square root of double precision machine epsilon
  times the smaller of the maximum speed and the local velocity scale.
- The objective does not require an initial impulse magnitude column or
  count the initial impulse in the delta-v objective.

The coordinates are chosen when the event builds its bounds. All evaluations
and hops in that mission use the same coordinates and Jacobian structure.
When the launch needs a scalar impulse, a restricted sector or asymmetric
declination, the spherical coordinates remain. For a free launch with an
exactly zero speed seed in Optimize mode, EMTG uses the midpoint of each
permitted angular range in that case. This makes the start deterministic.
The fallback still has vanishing angular sensitivities at zero.

## Constraints and derivatives

Let `v` be the outgoing excess velocity, `C3 = v dot v`, `L` the maximum
allowed speed, `s` the sine of the maximum declination and `eps` double
precision machine epsilon. The component limits and scales are `L, L, L*s`.
The event enforces

- `C3 / L^2 - 1 <= 0`
- `(v_z^2 - s^2 C3) / (C3 + eps L^2) <= 0` when the declination is limited.

The positive denominator preserves the cone, keeps its derivative finite
at the origin and improves resolution at small speeds. The normalized
constraint still admits numerical tolerance. At nonzero speed the maximum
excess in squared sine is `tolerance * (1 + eps L^2 / C3)`. At the apex
there is no physical direction and the cone gradient vanishes. Each
velocity component still has an independent unit derivative in the launch
state. Launch mass derivatives use the vehicle curve's slope with respect
to C3, including margin, mass cap and initial mass multiplier.

## Files and replay

The input options file keeps its original seed. A Cartesian solution's
`.emtg` report labels the three decision columns `V_infinity_out_x`,
`V_infinity_out_y` and `V_infinity_out_z`. Copy the complete labeled vector
into trialX to evaluate the answer or resume the same optimization.
Explicit Cartesian triplets retain their coordinates at any speed. Mixed
or incomplete Cartesian triplets are rejected. Legacy trialX evaluation
continues to use the supplied spherical components. Consumers that fix
scalar launch C3, including Atlas C3 transport, require spherical seeds.

## Verification

Run `ctest -R cartesian_launch --output-on-failure` in an IPOPT build.
The [Earth-Mars regression](../../scripts/check_cartesian_launch.py) compares
the analytic solver columns with centered physical evaluations, checks
the cone near zero, replays a reported iterate and compares solver traces
from equivalent launches. It avoids assuming that different solver builds
reach the same local optimum.

A longer check used the [Earth-Mars transfer](../../tests/fixtures/filament_earth_mars.emtgopt)
with the 1 kg virtual fuel error removed, objective 2, Optimize mode,
declination bounds of +/-28.5 degrees, feasibility tolerance 1e-8,
optimality tolerance 0.002 and a 2000 iteration cap. Two input directions
of (0, -20) and (180, 20) degrees at zero speed gave identical results in
each row on Windows x64 with IPOPT 3.14.11, MUMPS and one BLAS thread.

| Bound push and bound fraction | Mass in kg | Iterations | Maximum violation |
|---|---:|---:|---:|
| IPOPT defaults | 941.71469 | 109 | 3.56e-9 |
| Both 1e-6 | 509.86773 | 703 | 4.16e-11 |

The seed was feasible at 642.06175 kg. Coordinate invariance alone cannot
guarantee objective improvement. With a **nonzero** speed of 3.395e-10 km/s,
those directions are physically distinct. With the default settings the
two solves reached 509.87 kg and 690.97 kg. With both settings at 1e-6 one
hit the iteration cap infeasible and the other reached 876.93 kg. This
sensitivity is a reason to compare returned candidates against feasible
inputs and use multiple starts.
