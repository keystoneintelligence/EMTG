#pragma once

#include "doubleType.h"
#include <chrono>
#include <cstddef>
#include <optional>
#include <string>
#include <vector>

namespace EMTG
{
    class problem;

    // Termination describes the backend. Feasibility describes the physical
    // trajectory, which may instead come from the chaperone or an input.
    struct SolveAttempt
    {
        size_t number = 0;
        size_t flightTimeStart = 0;
        std::optional<int> scalingMethod;
        std::optional<int> rawCode;
        std::optional<size_t> iterations;
        std::optional<double> lastDualInfeasibility;
        std::string reason;
        std::string source = "solver";
        bool accepted = false;
        std::optional<bool> feasible;
        std::optional<double> objective;
        std::optional<double> constraintViolation;
        std::optional<double> boundViolation;
        double seconds = 0;
        double timeLimit = 0;

        void measure(problem& mission, const std::vector<doubleType>& x, const std::vector<doubleType>& f);
        std::string optimality(bool optimizing) const;
    };

    struct SolverResult
    {
        using Clock = std::chrono::steady_clock;
        Clock::time_point start = Clock::now();
        std::vector<SolveAttempt> attempts;
        std::optional<size_t> selectedAttempt;

        void write(problem& mission, bool completed) const;
    };
}
