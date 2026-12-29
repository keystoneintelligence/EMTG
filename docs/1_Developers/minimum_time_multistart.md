# Multiple starts for flight time

Run from the same directory as the original direct IPOPT or SNOPT solve
so that relative data paths and solver options are unchanged.

```sh
python scripts/minimum_time_multistart.py /path/to/EMTGv9 transfer.emtgopt --output comparison --days 90 --days 180 --days 365
```

The supplied options must use minimum time (objective 1), direct NLP
(run_inner_loop 3) and Optimize mode. Each --days argument supplies one
guess in days per phase in trial-vector order. For two phases, for example,
use `--days 90,365`. The guesses do not change flight-time bounds.

The original run always participates. The tool writes each input, solver
log and report to a fresh directory. results.json identifies the fastest
feasible published trajectory, including the first in case of a tie.
A retained incumbent can win even when IPOPT did not converge. Check
termination separately. Failed runs remain in the comparison and the
command exits unsuccessfully when none is feasible. The timeout is per
start. Extra starts increase runtime and do not guarantee a global optimum.
