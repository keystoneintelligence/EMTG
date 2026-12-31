#include "SolverResult.h"
#include "problem.h"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <locale>

namespace EMTG
{
    void SolveAttempt::measure(problem& mission, const std::vector<doubleType>& x, const std::vector<doubleType>& f)
    {
        const auto finite = [](const doubleType& value) { return std::isfinite(value _GETVALUE); };
        if (f.empty() || f.size() != mission.total_number_of_constraints
            || x.size() != mission.total_number_of_NLP_parameters
            || !std::all_of(f.begin(), f.end(), finite) || !std::all_of(x.begin(), x.end(), finite))
            return;

        double raw, constraints, distance, bounds;
        size_t worstX, worstF;
        mission.check_feasibility(x, f, worstX, worstF, raw, constraints, distance, bounds);
        if (!std::isfinite(constraints) || !std::isfinite(bounds))
            return;

        constraintViolation = constraints;
        boundViolation = bounds;
        feasible = std::max(constraints, bounds) <= mission.options.NLP_feasibility_tolerance;
        objective = f.front() _GETVALUE;
    }

    std::string SolveAttempt::optimality(bool optimizing) const
    {
        if (!optimizing)
            return "not_applicable";
        if (source == "solver" && accepted && feasible.value_or(false)
            && (reason == "converged" || reason == "acceptable"))
            return reason;
        return "unverified";
    }

    namespace
    {
        // Only fixed labels and numeric/boolean values enter this document.
        template<typename T>
        std::ostream& operator<<(std::ostream& out, const std::optional<T>& value)
        {
            if (value && std::isfinite(*value))
                return out << *value;
            return out << "null";
        }

        void write_outcome(std::ostream& out, const SolveAttempt& outcome, bool optimizing)
        {
            const auto optimality = outcome.optimality(optimizing);
            out << "\"termination_reason\": " << std::quoted(outcome.reason)
                << ", \"solution_source\": " << std::quoted(outcome.source)
                << ", \"raw_solver_code\": " << outcome.rawCode
                << ", \"iteration_count\": " << outcome.iterations
                << ", \"solver_accepted\": " << outcome.accepted
                << ", \"feasible\": " << outcome.feasible
                << ", \"constraint_violation\": " << outcome.constraintViolation
                << ", \"bound_violation\": " << outcome.boundViolation
                << ", \"objective\": " << outcome.objective
                << ", \"optimality\": " << std::quoted(optimality)
                << ", \"converged\": " << (optimality == "converged" || optimality == "acceptable");
        }
    }

    void SolverResult::write(problem& mission, bool completed) const
    {
        const auto& options = mission.options;
        const bool evaluation = options.run_inner_loop == InnerLoopSolverType::RUN_TRIALX;
        const bool optimizing = !evaluation && options.NLP_solver_mode == NLPMode::Optimize;
        const auto selected = completed ? selectedAttempt : std::nullopt;
        const auto match = std::find_if(attempts.begin(), attempts.end(),
            [&](const SolveAttempt& attempt) { return selected == attempt.number; });

        // Summarize the actual final trajectory. Later starts may have failed
        // or converged to a worse result, and a retained input has no solver.
        SolveAttempt result;
        if (!completed)
        {
            result.source = "none";
            result.reason = evaluation ? "evaluation_failure" : "no_result";
            if (!attempts.empty() && attempts.back().source == "none")
                result = attempts.back();
        }
        else
        {
            if (evaluation)
            {
                result.source = "trialX";
                result.reason = "evaluation_only";
            }
            else if (mission.retainedInitialGuess)
            {
                result.source = "initial_guess";
                result.reason = "retained_initial_guess";
            }
            else if (match != attempts.end())
            {
                result.source = match->source;
                result.reason = match->reason;
                result.rawCode = match->rawCode;
                result.iterations = match->iterations;
                result.accepted = match->accepted;
            }
            else if (options.run_inner_loop == InnerLoopSolverType::MBH)
            {
                result.source = "mbh_hop";
                result.reason = "screened";
            }
            else
            {
                result.source = "unknown";
                result.reason = "unknown";
            }
            result.measure(mission, mission.Xopt, mission.F);
        }

        const auto path = options.working_directory + "/" + options.mission_name + ".result.json";
        std::ofstream out(path);
        out.imbue(std::locale::classic());
        out << std::boolalpha << std::setprecision(17)
            << "{\n  \"schema_version\": 1,\n  \"run_completed\": " << completed
            << ",\n  \"inner_loop\": " << std::quoted(InnerLoopSolverTypeStrings.at(options.run_inner_loop))
            << ",\n  \"solver\": " << (evaluation ? "null" : options.NLP_solver_type == 2 ? "\"IPOPT\"" :
                                          options.NLP_solver_type == 0 ? "\"SNOPT\"" : "null")
            << ",\n  \"solver_mode\": ";
        if (evaluation)
            out << "null";
        else
            out << std::quoted(NLPModeStrings.at(options.NLP_solver_mode));
        out << ",\n  \"requested\": {\"feasibility_tolerance\": " << std::optional<double>(options.NLP_feasibility_tolerance)
            << ", \"optimality_tolerance\": " << std::optional<double>(options.NLP_optimality_tolerance)
            << ", \"iteration_limit\": " << options.NLP_iteration_limit
            << ", \"time_limit_seconds\": " << options.NLP_max_run_time << "},"
            << "\n  \"runtime_seconds\": " << std::chrono::duration<double>(Clock::now() - start).count()
            << ",\n  \"selected_attempt\": " << selected
            << ",\n  \"selected_flight_time_start\": "
            << (completed && options.run_inner_loop == InnerLoopSolverType::NLP
                ? std::optional<size_t>(mission.selectedFlightTimeStart) : std::nullopt)
            << ",\n  ";
        write_outcome(out, result, optimizing);
        out << ",\n  \"attempts\": [";
        for (size_t i = 0; i < attempts.size(); ++i)
        {
            const auto& attempt = attempts[i];
            out << (i == 0 ? "" : ",")
                << "\n    {\"attempt\": " << attempt.number
                << ", \"flight_time_start\": " << attempt.flightTimeStart
                << ", \"scaling_method\": " << attempt.scalingMethod
                << ", \"last_dual_infeasibility\": " << attempt.lastDualInfeasibility
                << ", \"time_limit_seconds\": " << attempt.timeLimit
                << ", \"runtime_seconds\": " << attempt.seconds << ", ";
            write_outcome(out, attempt, optimizing);
            out << "}";
        }
        out << "\n  ]\n}\n";
        out.close();
        if (!out)
            std::cerr << "Could not write solver result to " << path << std::endl;
    }
}
