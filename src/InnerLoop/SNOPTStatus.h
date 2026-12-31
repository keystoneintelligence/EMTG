#pragma once

namespace EMTG::Solvers
{
    // snOptA INFO codes (SNOPT 7.7 User's Guide, p. 22). The legacy
    // acceptance test INFO < 10 also admits non-optimal exits.
    inline const char* MapSNOPTTermination(int info)
    {
        switch (info)
        {
        case 1: return "converged";
        case 2: return "feasible_point";
        case 3: return "accuracy_not_reached";
        case 5: case 6: return "elastic_solution";
        case 11: case 12: case 13: case 14: case 15: case 16: return "infeasible";
        case 21: return "unbounded";
        case 31: case 32: return "iteration_limit";
        case 34: return "time_limit";
        case 41: case 42: case 43: case 44: case 45: return "numerical_failure";
        case 61: case 62: case 63: return "evaluation_failure";
        case 71: case 74: return "user_stop";
        default: return "solver_failure";
        }
    }
}
