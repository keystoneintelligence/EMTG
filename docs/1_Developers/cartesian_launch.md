# Zero-speed launch coordinates

For an ephemeris-pegged launch, changing either launch angle changes velocity
in proportion to excess speed. Both angle columns vanish at zero speed.
A solver moving the speed off its lower bound can then inherit an arbitrary
direction from the input file.

EMTG now represents that launch by three Cartesian velocity increments in
km/s when all the following conditions hold.

- The first event is an ephemeris-pegged launch with a launch vehicle,
  fixed initial mass or spacecraft thrusters. It permits zero speed and
  has a positive maximum speed. The angle intervals are ordered.
- The run is a direct optimization or seeded basin hopping in Optimize mode
  with an unfrozen launch. It has a complete seed in the usual speed,
  right ascension and declination coordinates. An out-of-range direction
  at tiny nonzero speed converts to the same physical vector. Its direction
  constraints remain active and the solver can correct the violation.
- Speed is at most the square root of double precision machine epsilon
  times the smaller of the maximum speed and the local velocity scale.

The event chooses coordinates before building the Jacobian. All evaluations
and hops use the same representation. Ordinary nonzero launches, positive
lower speed bounds, frozen launches and spherical trial evaluations keep
their existing coordinates.

## Speed and cost

Let `v` be the outgoing excess velocity, `C3 = v dot v`, `L` the speed limit
and `eps` double precision machine epsilon. The components carry the
velocity sensitivities directly, including three unit derivatives at zero.
The launch vehicle mass curve uses C3 and retains the margin, mass cap and
initial mass multiplier.

By default the speed limit is `C3 / L^2 - 1 <= 0`. A fourth decision variable
`s` in [0, L] replaces that row with a speed equality when any of the
following needs the magnitude.

- Objective 25 minimizes the initial impulse in km/s.
- Objective 0 includes the launch in total delta-v.
- The departure uses spacecraft propellant.
- Declination bounds are asymmetric or fixed.
- A replay explicitly includes the speed column.

For these cases, except at a prescribed pole, the equality is

```
(C3 - s^2) / (min(1, L) * sqrt(C3 + s^2 + (eps L)^2)) = 0
```

All speeds here are in km/s. The numerator gives the exact physical
relation. Above roundoff the normalized residual bounds the absolute
speed error, avoiding the square-root loss of accuracy of a plain squared
constraint. At the origin the equality gradient vanishes. A zero-speed
start remains a degenerate point for this equality, although the state
no longer has two insensitive angle columns. The solver can visit inconsistent
trial points and a feasible solution still allows the requested tolerance.

For a spacecraft burn, the rocket equation uses s. If both the encoded mass
M and its multiplier a vary, the pre-burn mass is M times a. The mass,
virtual fuel and virtual oxidizer derivatives include the distinct factors
a and M in their respective columns. This also applies to spherical burns.

## Direction limits

- For symmetric nonzero bounds of +/-d, retain the cone
  `(z^2 - sin(d)^2 C3) / (C3 + eps L^2) <= 0`. The vertical component
  has bounds +/-L sin(d). A full sphere needs no cone.
- Otherwise impose `sin(low) s <= z <= sin(high) s`.
  A fixed angle gives one equality. At a prescribed pole the three
  independent equalities are x = y = 0 and z = +/-s. There is no azimuth
  constraint or additional norm equality in that case.
- For a right ascension interval of width w below one revolution, let
  h be the horizontal speed and p the projection on the midpoint
  direction. Impose `(cos(w/2) h^2 - p h) / (h^2 + eps L^2) <= 0`.
  This covers wide sectors and intervals like 300 to 390 degrees.
  The extra factor h gives a continuous first derivative at the axis.
  For a fixed angle use a perpendicular equality and require a
  nonnegative forward projection to exclude the opposite ray.

Angles are undefined at zero speed. The cone and sector gradients vanish
there. For each linear direction residual involving components a and b,
divide by `sqrt(a^2 + b^2 + eps L^2)`. Use z and s for declination,
x and y for azimuth, and the constrained component and s at a pole.
The denominator stays positive at zero, keeps the sign of the residual
and makes small violations more visible. At sufficiently low speed
the regularization and feasibility tolerance still limit angular accuracy. Reported angles are for
display only.

## Files and replay

The input file keeps its original seed. An exported Cartesian trajectory
has columns `V_infinity_out_x`, `V_infinity_out_y` and `V_infinity_out_z`,
followed where needed by `V_infinity_out_speed`. Copy the complete
labeled vector into trialX to replay the result, including a nonzero one.
If the speed column is absent and required, EMTG computes it from the
triplet. An explicit value is checked through the equality. Incomplete
or mixed triplets and repeated speeds are rejected.

### Atlas warm starts

Atlas accepts a change between spherical, Cartesian and Cartesian with
speed only for the complete, ordered first ephemeris-pegged launch block.
The event prefix and all other decision labels must still match in order.
Post-run validation uses the returned vector's own bounds. A free-C3 replay
retains the original coordinates. For secant predictions involving Cartesian
coordinates, Atlas extrapolates the three velocity components and recomputes
the auxiliary speed if present.

Fixing C3 sets both impulse bounds to the same speed, so EMTG requires a
spherical seed even for C3 = 0. Atlas uses the requested speed and derives
the angles in radians from the Cartesian direction, removing the optional
speed column. It wraps right ascension into the mission sector where possible.
An exactly zero Cartesian vector cannot supply a direction for positive C3.
Atlas rejects that seed so continuation can try another one. A zero target
needs no direction and uses angles inside the launch limits.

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


## Restricted Earth-Mars launches

The same Earth-Mars fixture with an exactly zero launch, nominal virtual
fuel, 1e-8 feasibility tolerance, 0.002 optimality tolerance, 2,000
iterations and one BLAS thread gave the following IPOPT results on
Windows x64. This run used the launch changes alone on top of #37.
The last five cases maximize final mass. They are checks of feasible
local solutions. Two have less mass than the 642.062 kg seed. The
separate feasible-start safeguard in #35 is important for such solves.

| Case | Iterations | Maximum absolute violation | Result |
|---|---:|---:|---:|
| Objective 25 | 78 | 9.22e-9 | 9.22e-9 km/s vector norm, 1e-11 km/s scalar |
| Objective 0 including launch | 39 | 3.90e-9 | 2.99450 km/s total |
| Right ascension 0 to 90 degrees | 177 | 1.07e-9 | 727.453 kg |
| Right ascension -90 to 180 degrees | 441 | 9.04e-11 | 808.644 kg |
| Declination -10 to 20 degrees | 1310 | 3.51e-10 | 896.613 kg |
| Same declination, right ascension 300 to 390 degrees | 470 | 9.74e-10 | 628.435 kg |
| Fixed right ascension 35 and declination 10 degrees | 171 | 6.14e-9 | 577.591 kg |

The regression also replays a feasible zero-speed spacecraft burn and
checks a 1.1 km/s burn starting at 4,000 kg times 0.8. The rocket equation
predicts 491.526 kg fuel, 454.661 kg oxidizer and 2,253.813 kg after the
burn. Centered differences exercise both mass columns, speed, virtual
tanks, angular limits, objectives and physical trajectory rows.
